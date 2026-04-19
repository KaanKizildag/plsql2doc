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

def generate_mermaid_graph(pkg_deps, roadmap):
    """Mermaid.js formatında bir grafik oluşturur."""
    graph = "```mermaid\ngraph TD\n"
    graph += "    %% Bağımlılık Akış Diyagramı\n"
    
    # Düğümleri ve bağlantıları ekle
    for pkg, deps in pkg_deps.items():
        actual_deps = [d for d in deps if d in pkg_deps]
        if not actual_deps:
            graph += f"    {pkg}[{pkg} - Bağımsız]\n"
        for dep in actual_deps:
            # Bağımlılık yönü: Önce bağımlı olunan (DEP), sonra paket (PKG)
            graph += f"    {dep} --> {pkg}\n"
    
    graph += "\n    %% İşleme Sırası (Roadmap)\n"
    order_str = " --> ".join(roadmap)
    graph += f"    subgraph Isleme_Sirasi\n        {order_str}\n    end\n"
    graph += "```"
    return graph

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
        print(f"    - {block_name} analiz ediliyor...")
        raw = ollama_request(f"{ANALYSIS_PROMPT}\n\nKod:\n{block_code}")
        clean = ollama_request(f"{REVIEW_PROMPT}\n\nMetin:\n{raw}")
        full_report += f"## {i+1}. {block_name}\n\n{clean}\n\n---\n\n"

    output_path = os.path.join(target_folder, f"{pkg_name}.md")
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(full_report)
    return output_path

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
    pkg_to_file, pkg_deps = {}, {}

    for filename in pck_files:
        path = os.path.join(INPUT_FOLDER, filename)
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()
            pkg_name, deps = extract_package_info(content)
            if pkg_name:
                pkg_to_file[pkg_name] = path
                pkg_deps[pkg_name] = deps

    try:
        roadmap = get_processing_order(pkg_deps)
    except Exception as e:
        print(f"Hata: {e}"); return

    # Grafiği Oluştur ve Kaydet
    mermaid_graph = generate_mermaid_graph(pkg_deps, roadmap)
    with open(os.path.join(current_output_folder, "YOL_HARITASI.md"), 'w', encoding='utf-8') as f:
        f.write(f"# BAĞIMLILIK VE ANALİZ YOL HARİTASI\n\n{mermaid_graph}")

    print("\n[GÖRSEL YOL HARİTASI]")
    for pkg in roadmap:
        deps = [d for d in pkg_deps[pkg] if d in pkg_deps]
        dep_info = f" (Bağımlılıklar: {' -> '.join(deps)})" if deps else " (Bağımsız)"
        print(f"  {pkg}{dep_info}")

    print("\n" + "-"*40)
    for i, pkg in enumerate(roadmap):
        next_pkg = roadmap[i+1] if i+1 < len(roadmap) else "BİTTİ"
        print(f"[{i+1}/{len(roadmap)}] İŞLENİYOR: {pkg} | SONRAKİ: {next_pkg}")
        analyze_single_pck(pkg_to_file[pkg], pkg, current_output_folder)

    print("\n" + "="*60)
    print(f"ANALİZ TAMAMLANDI!")
    print(f"Yol Haritası ve Grafikler: {current_output_folder}\\YOL_HARITASI.md")
    print("="*60)

if __name__ == "__main__":
    main()
