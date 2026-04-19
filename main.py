import os
import re
import requests
from datetime import datetime

# --- YAPILANDIRMA ---
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen2.5-coder:1.5b"
INPUT_FILE = "dosyaniz.pck"
OUTPUT_FOLDER = "analiz_cikti"

# Klasör oluşturma
if not os.path.exists(OUTPUT_FOLDER):
    os.makedirs(OUTPUT_FOLDER)

# --- PROMPT'LAR ---
ANALYSIS_PROMPT = (
    "Sen bir Kıdemli İş Analistisin. Kodu oku ve iş kurallarını çıkar. "
    "ASLA KOD YAZMA. Sadece süreci anlat."
)

REVIEW_PROMPT = (
    "Sana bir iş analizi taslağı veriyorum. Bu metni şu kriterlere göre düzenle:\n"
    "1. İçeride kalmış tüm PL/SQL kodlarını sil ve yerine doğal dilde açıklama yaz.\n"
    "2. Cümleleri daha profesyonel ve akışkan bir Türkçe ile yeniden yaz.\n"
    "3. Teknik terimleri (örn. 'stok', 'limit') koru ama programlama terimlerini (örn. 'procedure', 'if-else') sil.\n"
    "4. Çıktı sadece temizlenmiş analiz metni olmalı, yorum yapma."
)

def ollama_request(prompt, model=MODEL_NAME):
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.1}
    }
    try:
        response = requests.post(OLLAMA_URL, json=payload)
        return response.json().get("response", "").strip()
    except Exception as e:
        return f"Hata: {str(e)}"

def calculate_success_rate(original_code, final_md):
    """
    Kaynak kod ile analiz dökümanı arasındaki uyumluluk oranını hesaplar.
    """
    # 1. Kaynak koddaki teknik aksiyonların (niyetlerin) tespiti
    intents = {
        "Veri Güncelleme/Kayıt": len(re.findall(r"(UPDATE|INSERT|DELETE|MERGE)", original_code, re.I)),
        "İş Mantığı Kontrolü": len(re.findall(r"(IF\s+|CASE\s+)", original_code, re.I)),
        "Hata Yönetimi": len(re.findall(r"(EXCEPTION|RAISE_APPLICATION_ERROR)", original_code, re.I)),
        "Veri Okuma/Sorgu": len(re.findall(r"(SELECT\s+.*?INTO)", original_code, re.I))
    }
    
    total_technical_points = sum(intents.values())
    if total_technical_points == 0: return 100

    # 2. Final dökümanında bu aksiyonların iş diliyle karşılık bulması
    # Analist dilinde kullanılan anahtar kelime grupları
    business_terms = {
        "güncelleme": [r"güncellen", r"kaydedilir", r"oluşturulur", r"yazılır", r"saklanır"],
        "kontrol": [r"kontrol edilir", r"doğrulanır", r"şartı", r"eğer", r"durumunda"],
        "hata": [r"hata", r"uyarı", r"durdurulur", r"izin verilmez", r"mesajı"],
        "okuma": [r"bilgisi alınır", r"kontrol edilir", r"sorgulanır", r"bakılır"]
    }

    found_points = 0
    # Her bir teknik niyet grubu için dökümanda en az bir açıklama var mı?
    if intents["Veri Güncelleme/Kayıt"] > 0:
        if any(re.search(term, final_md, re.I) for term in business_terms["güncelleme"]):
            found_points += intents["Veri Güncelleme/Kayıt"]
            
    if intents["İş Mantığı Kontrolü"] > 0:
        if any(re.search(term, final_md, re.I) for term in business_terms["kontrol"]):
            found_points += intents["İş Mantığı Kontrolü"]
            
    if intents["Hata Yönetimi"] > 0:
        if any(re.search(term, final_md, re.I) for term in business_terms["hata"]):
            found_points += intents["Hata Yönetimi"]

    if intents["Veri Okuma/Sorgu"] > 0:
        if any(re.search(term, final_md, re.I) for term in business_terms["okuma"]):
            found_points += intents["Veri Okuma/Sorgu"]

    # 3. Negatif Puan: Eğer dökümanda hala saf kod kaldıysa (istenenin aksine) puan düşür
    code_leakage = len(re.findall(r"(SELECT|UPDATE|INSERT|BEGIN|END;|PROCEDURE)", final_md, re.I))
    
    # Hesaplama
    raw_score = (found_points / total_technical_points) * 100
    final_score = raw_score - (code_leakage * 10) # Her sızan teknik kelime için %10 ceza
    
    return round(max(0, min(100, final_score)), 2)

def main():
    # 1. DOSYA OKUMA
    if not os.path.exists(INPUT_FILE):
        print(f"Hata: {INPUT_FILE} bulunamadı.")
        return
    with open(INPUT_FILE, 'r', encoding='utf-8') as f:
        content = f.read()

    # 2. İLK ANALİZ AŞAMASI
    print("Süreç 1: İlk Analiz Başlatılıyor...")
    raw_analysis = ollama_request(f"{ANALYSIS_PROMPT}\n\nKod:\n{content}")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    draft_filename = os.path.join(OUTPUT_FOLDER, f"analiz_taslak_{timestamp}.md")
    
    with open(draft_filename, 'w', encoding='utf-8') as f:
        f.write(raw_analysis)

    # 3. DENETİM (REVIEW) AŞAMASI
    print("Süreç 2: Final Düzenleme ve Kod Temizliği Yapılıyor...")
    final_content = ollama_request(f"{REVIEW_PROMPT}\n\nTaslak Metin:\n{raw_analysis}")
    
    final_filename = os.path.join(OUTPUT_FOLDER, f"analiz_final_{timestamp}.md")
    
    with open(final_filename, 'w', encoding='utf-8') as f:
        f.write(f"# FİNAL İŞ ANALİZİ DÖKÜMANI\nOluşturma Tarihi: {timestamp}\n\n{final_content}")

    # 4. BAŞARI RAPORLAMASI
    success_rate = calculate_success_rate(content, final_content)
    print("\n" + "="*30)
    print(f"ANALİZ RAPORU")
    print(f"Taslak Dosya: {draft_filename}")
    print(f"Final Dosya: {final_filename}")
    print(f"Koddan Arındırılma Başarı Oranı: %{success_rate}")
    print("="*30)

if __name__ == "__main__":
    main()