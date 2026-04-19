import os
import re
import requests
from datetime import datetime

# --- YAPILANDIRMA ---
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen3-coder:480b-cloud"
INPUT_FOLDER = "pck_kaynaklari"
BASE_OUTPUT_FOLDER = "analiz_cikti"

# Türkçe Ay İsimleri
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]

# --- PROMPT'LAR ---
ANALYSIS_PROMPT = (
    "Sen uzman bir İş Analistisin. Sana verilen PL/SQL kodunu bir iş akışına dönüştür.\n"
    "KURALLAR:\n"
    "1. KESİNLİKLE teknik kod parçası (SELECT, IF, BEGIN, UPDATE vb.) kullanma.\n"
    "2. Yazılımcı diliyle değil, profesyonel iş diliyle konuş.\n"
    "3. Sadece iş kurallarını ve sürecin adımlarını anlat.\n"
    "4. Çıktı sadece maddeler halinde iş süreci olsun."
)

REVIEW_PROMPT = (
    "Aşağıdaki analiz metnini temizle ve profesyonelleştir:\n"
    "1. Metinde kalmış olabilecek tüm teknik kalıntıları (değişken isimleri, SQL ifadeleri vb.) sil.\n"
    "2. Metni akışkan, profesyonel bir Türkçe ile yeniden kurgula.\n"
    "3. Çıktıda sadece analiz metni olsun, başka bir yorum yapma."
)

def get_readable_timestamp():
    now = datetime.now()
    return f"{now.day} {AYLAR[now.month-1]} {now.year} {now.strftime('%H:%M')}"

def ollama_request(prompt):
    payload = {"model": MODEL_NAME, "prompt": prompt, "stream": False, "options": {"temperature": 0.1}}
    try:
        response = requests.post(OLLAMA_URL, json=payload)
        return response.json().get("response", "").strip()
    except Exception as e:
        return f"Hata: {str(e)}"

def extract_package_info(content):
    pkg_match = re.search(r"CREATE\s+(?:OR\s+REPLACE\s+)?PACKAGE\s+(\w+)", content, re.I)
    pkg_name = pkg_match.group(1).upper() if pkg_match else None
    potential_deps = re.findall(r"(\w+)\.\w+", content, re.I)
    potential_deps = {d.upper() for d in potential_deps if d.upper() != pkg_name}
    return pkg_name, potential_deps

def split_functions_and_procedures(content):
    pattern = r"((?:PROCEDURE|FUNCTION)\s+(\w+).*?IS.*?END\s+\2;)"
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

def analyze_single_pck(file_path, pkg_name, target_folder):
    with open(file_path, 'r', encoding='utf-8') as f:
        content = f.read()

    sub_blocks = split_functions_and_procedures(content)
    readable_date = get_readable_timestamp()
    
    full_report = f"# İŞ ANALİZİ RAPORU: {pkg_name}\n"
    full_report += f"Analiz Tarihi: {readable_date}\n\n"
    
    if not sub_blocks:
        sub_blocks = [(content, "TÜM PAKET")]

    for i, (block_code, block_name) in enumerate(sub_blocks):
        print(f"    - {block_name} işleniyor...")
        raw = ollama_request(f"{ANALYSIS_PROMPT}\n\nKod:\n{block_code}")
        clean = ollama_request(f"{REVIEW_PROMPT}\n\nMetin:\n{raw}")
        full_report += f"## {i+1}. {block_name}\n\n{clean}\n\n---\n\n"

    output_path = os.path.join(target_folder, f"{pkg_name}.md")
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(full_report)
    return output_path

def main():
    print("="*60)
    print("PL/SQL AKILLI ANALİZ SİSTEMİ - FİNAL SÜRÜM")
    print("="*60)

    # Çalışma klasörü oluşturma
    session_id = datetime.now().strftime("%Y-%m-%d_%H-%M")
    current_output_folder = os.path.join(BASE_OUTPUT_FOLDER, f"ANALIZ_{session_id}")
    os.makedirs(current_output_folder, exist_ok=True)

    pck_files = [f for f in os.listdir(INPUT_FOLDER) if f.endswith('.pck')]
    pkg_to_file, pkg_deps = {}, {}

    for filename in pck_files:
        path = os.path.join(INPUT_FOLDER, filename)
        with open(path, 'r', encoding='utf-8') as f:
            pkg_name, deps = extract_package_info(f.read())
            if pkg_name:
                pkg_to_file[pkg_name] = path
                pkg_deps[pkg_name] = deps

    try:
        roadmap = get_processing_order(pkg_deps)
    except Exception as e:
        print(f"Hata: {e}"); return

    print(f"\n[YOL HARİTASI]")
    for i, pkg in enumerate(roadmap, 1):
        print(f"{i}. {pkg}")

    print("\n" + "-"*40)
    for i, pkg in enumerate(roadmap):
        next_pkg = roadmap[i+1] if i+1 < len(roadmap) else "BİTTİ"
        print(f"[{i+1}/{len(roadmap)}] ŞİMDİ: {pkg} | SONRAKİ: {next_pkg}")
        analyze_single_pck(pkg_to_file[pkg], pkg, current_output_folder)

    print("\n" + "="*60)
    print(f"ANALİZ TAMAMLANDI!")
    print(f"Çıktı Klasörü: {current_output_folder}")
    print("="*60)

if __name__ == "__main__":
    main()
