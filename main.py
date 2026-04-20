import os
import re
import requests
from datetime import datetime

# --- YAPILANDIRMA ---
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen2.5-coder:1.5b"
INPUT_FOLDER = "pck_kaynaklari"
BASE_OUTPUT_FOLDER = "analiz_cikti"

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]

# --- PROMPT'LAR ---
ANALYSIS_PROMPT = (
    "Sen bir Teknik İş Analistisin. Görevin PL/SQL kodundaki iş mantığını HİÇBİR DETAYI KAÇIRMADAN ve GENELLEME YAPMADAN özetlemektir.\n"
    "KESİN KURALLAR:\n"
    "1. Kodda tırnak içinde ('...') yazan tüm metinleri ve sabit değerleri OLDUĞU GİBİ raporda belirt.\n"
    "2. Sayısal limitleri ve hata kodlarını mutlaka koru.\n"
    "3. Giriş cümleleri kullanma. Doğrudan iş kurallarına geç.\n"
    "4. Sadece maddeler halinde, kısa ve öz cümleler kur.\n"
    "5. Teknik kod yazma ama işlevselliği tam yansıt."
)

REVIEW_PROMPT = (
    "Analiz metnini düzenle: Gereksiz ifadeleri sil, net iş kurallarını koru, özel değerleri genelleştirme."
)

# --- FİLTRELER ---
BLACKLIST_KEYWORDS = {
    'NEXTVAL', 'CURRVAL', 'SYSDATE', 'EXTRACT', 'TRIM', 'COUNT', 'SUM', 'AVG', 
    'MIN', 'MAX', 'CAST', 'TO_CHAR', 'TO_DATE', 'TO_NUMBER', 'TRUNC', 'NVL',
    'EXTRACT', 'ABS', 'ROUND', 'CEIL', 'FLOOR'
}

def get_readable_timestamp():
    now = datetime.now()
    return f"{now.day} {AYLAR[now.month-1]} {now.year} {now.strftime('%H:%M')}"

def ollama_request(prompt):
    payload = {"model": MODEL_NAME, "prompt": prompt, "stream": False, "options": {"temperature": 0.0}}
    try:
        response = requests.post(OLLAMA_URL, json=payload)
        return response.json().get("response", "").strip()
    except Exception as e:
        return f"Hata: {str(e)}"

def read_file_content(file_path):
    encodings = ['utf-8', 'windows-1254', 'latin-1']
    for encoding in encodings:
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    raise Exception(f"Dosya okunamadı (Encoding sorunu): {file_path}")

def extract_package_info(content):
    pkg_match = re.search(r"CREATE\s+(?:OR\s+REPLACE\s+)?PACKAGE\s+(?:BODY\s+)?(\w+)", content, re.I)
    pkg_name = pkg_match.group(1).upper() if pkg_match else None
    
    # Sadece PCK_ veya PKG_ ile başlayan paket isimlerini yakala
    potential_deps = re.findall(r"\b((?:PCK|PKG)_\w+)\.\w+", content, re.I)
    
    # Kara liste ve kendi paketini filtrele
    potential_deps = {
        d.upper() for d in potential_deps 
        if d.upper() != pkg_name and d.upper() not in BLACKLIST_KEYWORDS
    }
    return pkg_name, potential_deps

def split_functions_and_procedures(content):
    # Performans için daha kontrollü bir regex
    # Grupları (?:...) ile sınırlandırarak sadece tam kod ve isim dönmesini sağlıyoruz (2 değer).
    pattern = r"((?:PROCEDURE|FUNCTION)\s+(\w+)(?:.*?)\bIS\b(?:.*?)\bEND\s+(?:\2|);)"
    return re.findall(pattern, content, re.S | re.I)

def get_processing_order(pkg_deps):
    order, visited, temp = [], set(), set()
    def visit(pkg):
        if pkg in temp: raise Exception(f"Döngüsel bağımlılık: {pkg}")
        if pkg not in visited:
            temp.add(pkg)
            for dep in pkg_deps.get(pkg, []):
                if dep in pkg_deps: visit(dep)
            temp.remove(pkg)
            visited.add(pkg)
            order.append(pkg)
    for pkg in pkg_deps:
        if pkg not in visited: visit(pkg)
    return order

def extract_procedure_calls(content, pkg_name, current_idx=None, total_pkgs=None):
    # Prosedür/Fonksiyon bazlı paket çağrılarını yakalar
    blocks = split_functions_and_procedures(content)
    proc_deps = {}

    total_procs = len(blocks)
    for i, (block_code, block_name) in enumerate(blocks):
        block_name = block_name.upper()
        if current_idx and total_pkgs:
            print(f"    - [{current_idx}/{total_pkgs}] {pkg_name} > {block_name} bağımlılıkları taranıyor... ({i+1}/{total_procs})")

        # Sadece PCK_ veya PKG_ ile başlayan paket isimlerini yakala
        package_calls = re.findall(r"\b((?:PCK|PKG)_\w+)\.\w+", block_code, re.I)

        # Filtreleme
        deps = {
            c.upper() for c in package_calls 
            if c.upper() != pkg_name and c.upper() not in BLACKLIST_KEYWORDS
        }
        proc_deps[block_name] = list(deps)

    return proc_deps


def analyze_single_pck(file_path, pkg_name, target_folder, total_pkgs, current_pkg_idx, known_packages):
    content = read_file_content(file_path)

    sub_blocks = split_functions_and_procedures(content)
    proc_deps = extract_procedure_calls(content, pkg_name)
    readable_date = get_readable_timestamp()
    
    full_report = f"# İŞ ANALİZİ RAPORU: {pkg_name}\n"
    full_report += f"Analiz Tarihi: {readable_date}\n\n"
    
    # Dış Bağımlılıkları Tespit Et
    all_deps = set()
    for deps in proc_deps.values():
        all_deps.update(deps)
    
    external_deps = [d for d in all_deps if d not in known_packages]
    if external_deps:
        full_report += "### ⚠️ Dış Bağımlılıklar (Kaynak Kod Bulunamadı)\n"
        for ed in external_deps:
            full_report += f"- {ed}\n"
        full_report += "\n---\n\n"

    if not sub_blocks:
        sub_blocks = [(content, "TÜM PAKET")]

    for i, (block_code, block_name) in enumerate(sub_blocks):
        print(f"[{current_pkg_idx}/{total_pkgs}] İŞLENİYOR: {pkg_name} <{block_name.upper()}>")
        raw = ollama_request(f"{ANALYSIS_PROMPT}\n\nKod:\n{block_code}")
        clean = ollama_request(f"{REVIEW_PROMPT}\n\nMetin:\n{raw}")
        
        # Prosedürün bağımlı olduğu paketleri rapora ekle
        p_deps = proc_deps.get(block_name.upper(), [])
        dep_str = f"\n\n**Bağımlı Olduğu Paketler:** {', '.join(p_deps)}" if p_deps else ""
        
        full_report += f"## {i+1}. {block_name}\n\n{clean}{dep_str}\n\n---\n\n"

    output_path = os.path.join(target_folder, f"{pkg_name}.md")
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(full_report)
    return output_path, sub_blocks

def generate_mermaid_graph(pkg_deps, all_proc_deps, known_packages):
    """Mermaid.js formatında Prosedür -> Paket bağımlılık grafiği oluşturur."""
    graph = "```mermaid\ngraph LR\n" # Soldan sağa akış daha okunaklı olabilir
    graph += "    %% Prosedür -> Paket Bağımlılıkları\n"
    
    external_pkgs = set()
    
    for pkg, proc_dict in all_proc_deps.items():
        graph += f"    subgraph {pkg}_block [{pkg}]\n"
        for proc, deps in proc_dict.items():
            source_id = f"{pkg}_{proc}"
            graph += f"        {source_id}({proc})\n"
            for dep in deps:
                graph += f"        {source_id} --> {dep}\n"
                if dep not in known_packages:
                    external_pkgs.add(dep)
        graph += "    end\n"
    
    if external_pkgs:
        graph += "\n    %% Dış Paketler (Kaynağı Olmayan)\n"
        for ep in external_pkgs:
            graph += f"    {ep}:::external\n"
        graph += "    classDef external fill:#f96,stroke:#333,stroke-width:2px,stroke-dasharray: 5 5\n"

    graph += "```"
    return graph

def main():
    print("="*60)
    print("PL/SQL AKILLI ANALİZ VE GÖRSEL YOL HARİTASI")
    print("="*60)

    session_id = datetime.now().strftime("%Y-%m-%d_%H-%M")
    current_output_folder = os.path.join(BASE_OUTPUT_FOLDER, f"ANALIZ_{session_id}")
    os.makedirs(current_output_folder, exist_ok=True)

    if not os.path.exists(INPUT_FOLDER):
        print(f"Hata: {INPUT_FOLDER} bulunamadı."); return

    pck_files = [f for f in os.listdir(INPUT_FOLDER) if f.endswith('.pck')]
    total_files = len(pck_files)
    print(f"Bulunan dosya sayısı: {total_files}")
    
    pkg_to_file, pkg_deps, all_proc_deps = {}, {}, {}

    for i, filename in enumerate(pck_files):
        print(f"--- [{i+1}/{total_files}] {filename} analiz ediliyor (Bağımlılıklar çıkarılıyor)...")
        path = os.path.join(INPUT_FOLDER, filename)
        try:
            content = read_file_content(path)
            pkg_name, deps = extract_package_info(content)
            if pkg_name:
                pkg_to_file[pkg_name] = path
                pkg_deps[pkg_name] = deps
                all_proc_deps[pkg_name] = extract_procedure_calls(content, pkg_name, i+1, total_files)
            else:
                print(f"    Uyarı: {filename} içinde PACKAGE tanımı bulunamadı.")
        except Exception as e:
            print(f"Hata ({filename}): {e}")

    known_packages = set(pkg_deps.keys())

    print("Görsel grafik (Mermaid) oluşturuluyor...")
    mermaid_graph = generate_mermaid_graph(pkg_deps, all_proc_deps, known_packages)
    with open(os.path.join(current_output_folder, "YOL_HARITASI.md"), 'w', encoding='utf-8') as f:
        f.write(f"# PROSEDÜR VE PAKET BAĞIMLILIK HARİTASI\n\n{mermaid_graph}")

    print("\n" + "-"*40)
    print("Grafik oluşturuldu. Ollama analizi başlatılıyor...")

    # İşleme sırası için hala get_processing_order'ı kullanalım (mantıklı bir sıra için)
    try:
        roadmap = get_processing_order(pkg_deps)
    except:
        roadmap = list(pkg_deps.keys())

    total_pkgs = len(roadmap)
    for i, pkg in enumerate(roadmap):
        analyze_single_pck(pkg_to_file[pkg], pkg, current_output_folder, total_pkgs, i+1, known_packages)

    print("\n" + "="*60)
    print(f"ANALİZ TAMAMLANDI!")
    print(f"Bağımlılık Haritası: {current_output_folder}\\YOL_HARITASI.md")
    print("="*60)

if __name__ == "__main__":
    main()
