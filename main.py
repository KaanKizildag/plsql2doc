import os
import re
import requests
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

# --- YAPILANDIRMA ---
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen2.5-coder:1.5b"
INPUT_FOLDER = "pck_kaynaklari"
BASE_OUTPUT_FOLDER = "analiz_cikti"
MAX_WORKERS = 3  # Ollama'ya aynı anda gidecek paralel istek sayısı

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]

# --- PROMPT'LAR ---
ANALYSIS_PROMPT = (
    "Sen bir Teknik İş Analistisin. Görevin PL/SQL kodundaki iş mantığını ÖZETLEMEKTİR.\n"
    "KESİN KURALLAR:\n"
    "1. SADECE birkaç cümle ile işlevin ne yaptığını açıkla.\n"
    "2. KESİNLİKLE hiçbir kod parçası, SQL cümlesi veya teknik syntax çıktıya ekleme.\n"
    "3. Kodda tırnak içinde ('...') yazan tüm metinleri, sabit değerleri ve hata mesajlarını OLDUĞU GİBİ belirt.\n"
    "4. Giriş cümleleri (Örn: 'Bu prosedür...') kullanma, doğrudan iş kuralına geç.\n"
    "5. Çıktı çok kısa ve net olmalıdır."
)

REVIEW_PROMPT = "Metni düzenle: Gereksiz ifadeleri temizle, net iş kurallarını koru, kod içermediğinden emin ol."

# --- FİLTRELER ---
BLACKLIST_KEYWORDS = {
    'NEXTVAL', 'CURRVAL', 'SYSDATE', 'EXTRACT', 'TRIM', 'COUNT', 'SUM', 'AVG', 
    'MIN', 'MAX', 'CAST', 'TO_CHAR', 'TO_DATE', 'TO_NUMBER', 'TRUNC', 'NVL',
    'ABS', 'ROUND', 'CEIL', 'FLOOR'
}

def get_readable_timestamp():
    now = datetime.now()
    return f"{now.day} {AYLAR[now.month-1]} {now.year} {now.strftime('%H:%M')}"

import threading

# --- GLOBAL LOG LOCK ---
log_lock = threading.Lock()
LOG_FILE = "ollama_trace.log"

def ollama_request(prompt, label="LLM"):
    start_time = time.time()
    payload = {"model": MODEL_NAME, "prompt": prompt, "stream": False, "options": {"temperature": 0.0}}
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=90)
        res_json = response.json()
        output = res_json.get("response", "").strip()
        duration = time.time() - start_time
        
        # Log dosyasına tam detayıyla yaz (Flux/Stream formatında)
        with log_lock:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{'='*80}\n")
                f.write(f"ZAMAN: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"ETİKET: {label}\n")
                f.write(f"SÜRE: {duration:.2f} saniye\n")
                f.write(f"{'-'*40} REQUEST {'-'*40}\n")
                f.write(f"{prompt}\n")
                f.write(f"{'-'*40} RESPONSE {'-'*40}\n")
                f.write(f"{output}\n")
                f.write(f"{'='*80}\n\n")

        p_summary = prompt.replace('\n', ' ')[:60]
        o_summary = output.replace('\n', ' ')[:80]
        print(f"    [LOG - {label}] Süre: {duration:.2f}sn | Prompt: {p_summary}... | Cevap: {o_summary}...")
        
        return output
    except Exception as e:
        error_msg = f"Hata: {str(e)}"
        with log_lock:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"!!! HATA [{label}]: {error_msg}\n")
        return error_msg

def read_file_content(file_path):
    encodings = ['utf-8', 'windows-1254', 'latin-1']
    for encoding in encodings:
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    return None

def extract_package_info(content):
    pkg_match = re.search(r"CREATE\s+(?:OR\s+REPLACE\s+)?PACKAGE\s+(?:BODY\s+)?(\w+)", content, re.I)
    pkg_name = pkg_match.group(1).upper() if pkg_match else None
    potential_deps = re.findall(r"\b((?:PCK|PKG)_\w+)\.\w+", content, re.I)
    potential_deps = {d.upper() for d in potential_deps if d.upper() != pkg_name and d.upper() not in BLACKLIST_KEYWORDS}
    return pkg_name, potential_deps

def split_functions_and_procedures(content):
    pattern = r"((?:PROCEDURE|FUNCTION)\s+(\w+)(?:.*?)\bIS\b(?:.*?)\bEND\s+(?:\2|);)"
    return re.findall(pattern, content, re.S | re.I)

def extract_procedure_calls(content, pkg_name):
    blocks = split_functions_and_procedures(content)
    proc_deps = {}
    for block_code, block_name in blocks:
        block_name = block_name.upper()
        package_calls = re.findall(r"\b((?:PCK|PKG)_\w+)\.\w+", block_code, re.I)
        deps = {c.upper() for c in package_calls if c.upper() != pkg_name and c.upper() not in BLACKLIST_KEYWORDS}
        proc_deps[block_name] = list(deps)
    return proc_deps

def generate_mermaid_graph(all_proc_deps, known_packages, output_folder):
    print("[GRAFİK] Mermaid haritası oluşturuluyor...")
    graph = "```mermaid\ngraph LR\n"
    external_pkgs = set()
    for pkg, proc_dict in all_proc_deps.items():
        graph += f"    subgraph {pkg}_block [{pkg}]\n"
        for proc, deps in proc_dict.items():
            source_id = f"{pkg}_{proc}"
            graph += f"        {source_id}({proc})\n"
            for dep in deps:
                graph += f"        {source_id} --> {dep}\n"
                if dep not in known_packages: external_pkgs.add(dep)
        graph += "    end\n"
    if external_pkgs:
        graph += "\n    %% Dış Bağımlılıklar\n"
        for ep in external_pkgs:
            graph += f"    {ep}:::external\n"
        graph += "    classDef external fill:#f96,stroke:#333,stroke-dasharray: 5 5\n"
    graph += "```"
    
    with open(os.path.join(output_folder, "YOL_HARITASI.md"), 'w', encoding='utf-8') as f:
        f.write(f"# PROSEDÜR VE PAKET BAĞIMLILIK HARİTASI\n\n{graph}")
    print("[GRAFİK] Tamamlandı: YOL_HARITASI.md")

def process_procedure(pkg_name, block_name, block_code, proc_deps_list):
    print(f"    > Başlatıldı: {pkg_name}.{block_name}")
    raw = ollama_request(f"{ANALYSIS_PROMPT}\n\nKod:\n{block_code}", label=f"ANALİZ: {block_name}")
    clean = ollama_request(f"{REVIEW_PROMPT}\n\nMetin:\n{raw}", label=f"REVIEW: {block_name}")
    dep_str = f"\n\n**Bağımlılıklar:** {', '.join(proc_deps_list)}" if proc_deps_list else ""
    return f"## {block_name}\n\n{clean}{dep_str}\n\n---\n\n"

def analyze_package_parallel(pkg_name, file_path, target_folder, known_packages):
    print(f"[PAKET] İşleniyor: {pkg_name}")
    content = read_file_content(file_path)
    if not content: return
    
    sub_blocks = split_functions_and_procedures(content)
    proc_deps_map = extract_procedure_calls(content, pkg_name)
    
    readable_date = get_readable_timestamp()
    report = f"# İŞ ANALİZİ RAPORU: {pkg_name}\nAnaliz Tarihi: {readable_date}\n\n"
    
    all_deps = set()
    for d in proc_deps_map.values(): all_deps.update(d)
    external_deps = [d for d in all_deps if d not in known_packages]
    if external_deps:
        report += "### ⚠️ Kaynak Kodu Bulunamayan Dış Paketler\n"
        for ed in external_deps: report += f"- {ed}\n"
        report += "\n---\n\n"

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(process_procedure, pkg_name, name, code, proc_deps_map.get(name.upper(), [])) 
                   for code, name in sub_blocks]
        for future in futures:
            report += future.result()

    with open(os.path.join(target_folder, f"{pkg_name}.md"), 'w', encoding='utf-8') as f:
        f.write(report)
    print(f"[PAKET TAMAM] {pkg_name}")

def main():
    print("="*60 + "\nPL/SQL AKILLI ANALİZ (PARALEL SÜREÇ)\n" + "="*60)
    
    if not os.path.exists(INPUT_FOLDER):
        print(f"[HATA] {INPUT_FOLDER} klasörü bulunamadı!")
        return

    pck_files = [f for f in os.listdir(INPUT_FOLDER) if f.endswith('.pck')]
    if not pck_files:
        print(f"[UYARI] {INPUT_FOLDER} klasöründe .pck dosyası bulunamadı.")
        return

    print(f"[BİLGİ] {len(pck_files)} adet dosya bulundu. Tarama başlatılıyor...")

    session_id = datetime.now().strftime("%Y-%m-%d_%H-%M")
    current_output_folder = os.path.join(BASE_OUTPUT_FOLDER, f"ANALIZ_{session_id}")
    os.makedirs(current_output_folder, exist_ok=True)

    pkg_to_file, all_proc_deps, known_packages = {}, {}, set()

    # 1. Tarama ve Haritalama
    for i, filename in enumerate(pck_files):
        print(f"[{i+1}/{len(pck_files)}] Taranıyor: {filename}")
        path = os.path.join(INPUT_FOLDER, filename)
        content = read_file_content(path)
        if content:
            pkg_name, _ = extract_package_info(content)
            if pkg_name:
                pkg_to_file[pkg_name] = path
                known_packages.add(pkg_name)
                all_proc_deps[pkg_name] = extract_procedure_calls(content, pkg_name)
            else:
                print(f"    ! Uyarı: {filename} içinde paket tanımı bulunamadı.")

    print(f"[BİLGİ] Tarama bitti. {len(known_packages)} paket tanımlandı.\n")

    # 2. Paralel İşlemler (Graf ve Analiz)
    with ThreadPoolExecutor(max_workers=2) as main_executor:
        print("[SİSTEM] Grafik ve Analiz iş parçacıkları başlatılıyor...")
        # Graf oluşturma
        main_executor.submit(generate_mermaid_graph, all_proc_deps, known_packages, current_output_folder)
        
        # Analizler
        for pkg_name, path in pkg_to_file.items():
            analyze_package_parallel(pkg_name, path, current_output_folder, known_packages)

    print("\n" + "="*60 + f"\nTÜM İŞLEMLER TAMAMLANDI!\nÇıktı Dizini: {current_output_folder}\n" + "="*60)

if __name__ == "__main__":
    main()
