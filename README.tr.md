# EXOFASTv2 Batch Transit Modelling (Toplu Geçiş Modelleme)

[![CI](https://github.com/duruburak/EXOFASTv2-Batch-Transit-Modelling/actions/workflows/ci.yml/badge.svg)](https://github.com/duruburak/EXOFASTv2-Batch-Transit-Modelling/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)

> 🌐 **Dil:** [English (README.md)](README.md) | **Türkçe**

[**EXOFASTv2**](https://github.com/jdeast/EXOFASTv2) kullanarak **onlarca veya yüzlerce tekil ötegezegen geçiş ışık eğrisini paralel ve toplu şekilde** modellemek için hazırlanmış sade, taşınabilir komut satırı aracı ve sarmalayıcı betikler.

Ticari IDL lisansı gerektirmeden ücretsiz **GDL v1.1+** ile (Windows WSL, Linux veya macOS üzerinde) çalışır; ayrıca **ticari IDL** kurulumlarını da doğrudan destekler.

**Yüzlerce gerçek geçiş ışık eğrisinde** (TESS, ETD, literatür ve yer tabanlı gözlemler) doğrulanmıştır: otomatik veri temizleme, paralel toplu çalıştırma (batch), kaldığı yerden devam etme (auto-resume), kalite kontrol (QC) grafikleri ve kronolojik geçiş-ortası zamanı (`tc` ve `tco`) dışa aktarımı sunar.

---

## Neden Bu Araç?

EXOFASTv2 ile geçişleri tek tek modellemek; her dosyanın adını ve formatını düzeltmek, bozuk/NaN satırları ayıklamak, yakınsama loglarını takip etmek ve CSV çıktılarını tek tek toplamak ciddi zaman alır. Bu repo işi **basit** tutar (sadece 3 ana kod dosyası: `batch_exofastv2.py`, `fit_transit_single.pro`, `gdl_shims.pro`):

- **Ham verilerinize asla dokunulmaz:** `--data-dir` ile kendi klasörünüzü verirsiniz; tüm temizlenmiş kopyalar ve çıktılar `--out-dir` altına yazılır.
- **Her ortamda çalışır:** Windows + WSL + GDL, doğrudan Linux/macOS + GDL veya ticari IDL (`--runtime wsl-gdl | gdl | idl`).
- **Orijinal EXOFASTv2 kodunu değiştirmez:** Resmi [`jdeast/EXOFASTv2`](https://github.com/jdeast/EXOFASTv2) reposunu bilgisayarınızda istediğiniz yere klonlayıp yolunu vermeniz yeterlidir.
- **Paralel ve partili (batch) çalıştırma:** Aynı anda kaç geçişin koşacağını (`--workers`) ve tek seferde en fazla kaç geçiş yapılacağını (`--batch-size`) seçebilirsiniz; yakınsamış geçişler tekrar çalıştırıldığında otomatik atlanır.
- **Gerçek tecrübeden gelen astrofiziksel ve teknik korumalar:** Büyük toplu geçiş modellemelerinde yakalanan tuzaklar varsayılan olarak önlenmiştir (Bölüm 5).

---

## 1. Kurulum ve EXOFASTv2 Bağlantısı

> **Önemli:** Resmi `EXOFASTv2` kod tabanının tamamı **bu repoya kopyalanmamıştır** (yalnızca `gdl_shims.pro` içindeki iki küçük GDL uyumluluk sarmalayıcısı ve `patches/` altındaki opsiyonel yama BSD 3-Clause lisansıyla upstream'den uyarlanmıştır; bkz. [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)). Resmi repoyu ayrı klonlayın ve yayınlarınızda **Eastman et al. (2019, arXiv:1907.09480)** makalesine atıf yapın.

**Asgari gereksinimler:** **Python >= 3.10**, ve **GDL >= 1.1** (yerel `SAVE` desteği için şart) veya **ticari IDL >= 8.5**.

### Adım 1A — Resmi EXOFASTv2 reposunu klonlayın (istediğiniz klasöre!)

EXOFASTv2'yi **aynı klasöre koymak zorunda değilsiniz** — diskinizde herhangi bir yere klonlayabilirsiniz, **ancak klasör yolunda birebir `EXOFASTv2` adı geçmelidir** (upstream `exofastv2.pro` bunu denetler):

```bash
git clone https://github.com/jdeast/EXOFASTv2.git /istediginiz/klasor/EXOFASTv2
```

> **WSL ipucu:** `EXOFASTv2` reposunu WSL'in kendi Linux diskine (örn. `~/EXOFASTv2`) klonlamak hem harici disk bağlama sorunlarını önler hem de her fit başındaki dosya taramasını hızlandırır.

`batch_exofastv2.py` aracı `EXOFASTv2` klasörünüzü şu sırayla otomatik bulur:
1. Komut satırı argümanı: `--exofast-dir /yol/EXOFASTv2` (Windows + WSL kullanırken hem `E:\Araclar\EXOFASTv2` gibi Windows yolu, hem `/home/kullanici/EXOFASTv2` gibi WSL Linux yolu doğrudan çalışır!)
2. Ayar dosyası: `config.yaml` içindeki `exofast_dir:` satırı
3. Ortam değişkeni: `EXOFAST_PATH=/yol/EXOFASTv2`
4. Otomatik yedek: İsterseniz bu reponun içine `./EXOFASTv2` olarak klonladığınızda ekstra parametre vermeden otomatik bulunur.

### Adım 1B — Çalışma Ortamınızı Seçin (BİRİNİ kurun)

#### Seçenek 1: Windows + WSL + GDL >= 1.1 (Ücretsiz, IDL lisansı gerekmez — test ettiğimiz ortam)
1. Windows PowerShell üzerinden WSL Ubuntu kurun: `wsl --install -d Ubuntu`
2. WSL içinde **GDL >= 1.1** ile `astrolib` ve `coyote` kütüphanelerini kurun:
   - *Ubuntu sürüm notu:* Ubuntu 22.04 `apt` deposunda GDL 1.0.1, 24.04 deposunda 1.0.4 bulunur (yerel `SAVE` için yetersizdir). GDL 1.1+ içeren Ubuntu 25.04+ / Debian testing kullanın veya [gnudatalanguage/gdl](https://github.com/gnudatalanguage/gdl) kaynağından derleyin. Sürümü `gdl --version` ile doğrulayın.
   ```bash
   sudo apt update
   sudo apt install -y gnudatalanguage git
   sudo mkdir -p /usr/share/gnudatalanguage
   sudo git clone https://github.com/wlandsman/IDLAstro.git /usr/share/gnudatalanguage/astrolib
   sudo git clone https://github.com/idl-coyote/coyote.git /usr/share/gnudatalanguage/coyote
   ```
3. Windows tarafında Python bağımlılıklarını kurun (Python >= 3.10):
   ```bash
   pip install -r requirements.txt
   ```
4. Çalıştırırken `--runtime wsl-gdl` (veya Windows'ta bunu otomatik seçen `--runtime auto`) kullanın.
   - *WSL'de harici disk notu:* Verileriniz veya `EXOFASTv2` harici bir Windows sürücüsündeyse (örn. `E:`) ve WSL otomatik bağlamadıysa, WSL içinde bir kez `sudo mkdir -p /mnt/e && sudo mount -t drvfs E: /mnt/e` çalıştırmanız yeterlidir.

#### Seçenek 2: Doğrudan Linux veya macOS + GDL >= 1.1 (Ücretsiz — *yerel Linux/macOS henüz bağımsız test edilmedi*)
1. **GDL >= 1.1** kurun (Linux: `gdl --version` ile doğrulayın veya [gnudatalanguage/gdl](https://github.com/gnudatalanguage/gdl) üzerinden derleyin; macOS: MacPorts `gnudatalanguage` veya resmi GDL sürümlerine bakın) ve `IDLAstro` ile `coyote` kütüphanelerini indirin.
2. Python paketlerini kurun: `pip install -r requirements.txt`.
3. `--runtime gdl` (veya `--runtime auto`) ile çalıştırın. `astrolib`/`coyote` farklı bir dizindeyse `config.yaml` içindeki `extra_lib_dirs` listesine ekleyin.

#### Seçenek 3: Doğrudan Ticari IDL >= 8.5 (Linux / macOS / Windows — *henüz bağımsız test edilmedi*)
1. `idl` komutunun `PATH` üzerinde, `IDLAstro` ve `coyote` kütüphanelerinin de IDL yolunuzda (veya `extra_lib_dirs` içinde) olduğundan emin olun.
2. Python paketlerini kurun: `pip install -r requirements.txt`.
3. `--runtime idl` ile çalıştırın. **Not:** `idl` modunda `gdl_shims.pro` **yüklenmez**, böylece EXOFASTv2 kendi orijinal IDL rutinleriyle çalışır; ayrıca IDL'de `--nthreads N` ile tek geçiş içi çoklu iş parçacığı da kullanabilirsiniz.

### Adım 1C — Ortamı Doğrulayın

```bash
python batch_exofastv2.py check --exofast-dir /yol/EXOFASTv2
```

---

## 2. Kendi Verilerinizi ve Ayarlarınızı Hazırlama

### A. Klasör Düzeni

İki klasör düzeni de doğrudan desteklenir (ayrıntı için [`examples/expected_layout.md`](examples/expected_layout.md)):

**Seçenek 1 — Düz klasör (en basit):**
```text
gecislerim/
├── n20230225.TESS.TESS.dat
├── n20230228.TESS.TESS.dat
└── gecis_03.txt
```

**Seçenek 2 — Alt klasörlü düzen (TESS + farklı filtre/teleskoplar için ideal):**
```text
gecislerim/
├── TESS/
│   ├── Sector14/lc_01.dat
│   └── Sector40/lc_02.dat
└── YerTabanli_R/
    └── 20240815_gozlem.txt
```

### B. Işık Eğrisi Formatı ve Dosya Adlandırma

- **Sütunlar:** Boşlukla ayrılmış **3 sütun**: `BJD_TDB  FLUX  ERR` (yaklaşık `1.0` etrafında normalize akı, pozitif hata).
  - *Otomatik temizleme:* TESS Python betiklerinden sık çıkan 4 sütunlu indeksli dosyalar (`0 2459000.5 1.000 0.0005`), boş satırlar, `NaN`/`Inf` değerleri ve `err <= 0` satırları `prepare` adımında otomatik temizlenir.
  - *Detrending sütunları:* İlk sütunu `BJD_TDB > 2400000` olan 4+ sütunlu dosyalar ve `#` ile başlayan başlıkları (`#BJD_TDB FLUX ERR MAIRMASS SKY` gibi) korunur.
- **EXOFASTv2 dosya adı kuralı:** `nYYYYMMDD.FILTRE.TELESKOP.dat` (ör. `n20240529.TESS.TESS.dat`).
  - Dosyalarınız zaten bu isimdeyse `FILTRE` ve `TELESKOP` dosya adından otomatik okunur.
  - Değilse, `prepare` adımı orijinal dosyalara dokunmadan `--out-dir/runs/<id>/` içine uygun isimle temiz kopyalar oluşturur (`--band`/`--telescope` veya `config.yaml` içindeki `rules` kurallarına göre).
- **Geçerli Claret kenar kararması `BAND` (filtre) isimleri:**
  `U`, `B`, `V`, `R`, `I`, `J`, `H`, `K`, `Sloanu`, `Sloang`, `Sloanr`, `Sloani`, `Sloanz`, `Kepler`, `CoRoT`, `TESS`, `Spit36`, `Spit45`, `Spit58`, `Spit80`, `u`, `b`, `v`, `y`.

### C. Prior Dosyası (`.priors`) Nasıl Hazırlanır?

Açıklamalı örnek için [`examples/sample.priors`](examples/sample.priors) dosyasına bakın. Temel format:
- `parametre deger` → yalnızca başlangıç tahmini (parametre serbest fit edilir)
- `parametre deger hata` → Gaussian prior (`deger ± hata`)
- `parametre deger 0` → **sabit** parametre

**Tekil geçiş zamanlaması (TTV / O−C)** için önerilen kurallar:
1. **Yörünge dönemini sabitleyin:** `logp <log10(P_gun)> 0`
2. **`tc` için prior koymayın:** EXOFASTv2 her ışık eğrisinin zaman penceresinden başlangıç orta zamanını kendi bulur.
3. **Literatür yıldız prior'larını verin:** `rstar`, `teff`, `feh` için Gaussian prior; `logmstar`, `p` ($R_p/R_*$), `cosi` için başlangıç değeri.
4. **Gezegen kütlesi biliniyorsa** `mpsun <M_p/M_sun> <hata>` ekleyin. Bilinmiyorsa betik bunu güvenli biçimde otomatik yönetir (Bölüm 5).

---

## 3. Toplu Modelleme: 4 Basit Adım

### Hızlı Başlangıç (Config yazmadan tek tek CLI ile)

```bash
# 1. Işık eğrilerini tara, temizle ve hazırla (orijinallere dokunulmaz)
python batch_exofastv2.py prepare \
  --data-dir ./examples \
  --prior ./examples/sample.priors \
  --out-dir ./results_example \
  --target OrnekGezegenb \
  --period 3.0 \
  --band TESS --telescope TESS

# 2. Paralel çalıştır (kesilirse kaldığı yerden otomatik devam eder!)
python batch_exofastv2.py run \
  --out-dir ./results_example \
  --exofast-dir /yol/EXOFASTv2 \
  --workers 4

# 3. Kalite kontrol (QC) tablosu ve her geçiş için fit + artık grafiği üret
python batch_exofastv2.py qc --out-dir ./results_example

# 4. Kronolojik geçiş-ortası zamanı tablosunu (tc ve tco) dışa aktar
python batch_exofastv2.py export --out-dir ./results_example
```

### Gerçek Projeler İçin Önerilen Yol (`config.yaml` ile)

[`config.example.yaml`](config.example.yaml) dosyasını `config.yaml` olarak kopyalayıp kendi yollarınızı, filtre kurallarınızı ve model ayarlarınızı bir kez yazın:

```bash
python batch_exofastv2.py check   --config config.yaml
python batch_exofastv2.py prepare --config config.yaml
python batch_exofastv2.py run     --config config.yaml --workers 4 --batch-size 20
python batch_exofastv2.py qc      --config config.yaml
python batch_exofastv2.py export  --config config.yaml
```

> **Partili (batch) çalıştırma ve kaldığı yerden devam:** `--batch-size 20` verirseniz henüz yakınsamamış en fazla 20 geçiş çalıştırılır ve durur. Aynı komutu tekrar çalıştırdığınızda yakınsamış (`Rz < 1.01` ve `Tz > 1000`) geçişler otomatik atlanır ve sonraki 20'ye geçilir!

---

## 4. Önerilen Paralellik (`--workers`) ve Ortalama Süreler

GDL her bir EXOFASTv2 fitini **tek CPU iş parçacığı (1 thread)** üzerinde çalıştırır. Dolayısıyla hızlanma, `--workers` ile aynı anda birden fazla bağımsız geçişi paralel çalıştırarak sağlanır. Her worker yalnızca **~0.3–0.6 GB RAM** kullanır; temel belirleyici fiziksel CPU çekirdek sayısıdır.

### Önerilen `--workers` Aralığı

| Bilgisayar İşlemcisi | Önerilen `--workers` | Açıklama |
| :--- | :---: | :--- |
| 4 çekirdekli dizüstü | `2–3` | Sistemi kilitlemeden rahat çalışma |
| 6–8 çekirdekli PC / dizüstü | **`4–5`** *(varsayılan: 4)* | Hız ve ısınma arasında en verimli aralık |
| 12–16+ çekirdekli iş istasyonu | `6–10` | Fiziksel çekirdek sayısının ~%75'ini aşmayın |

### Ortalama Süreler (Gerçek Geçişlerde, WSL + GDL v1.1.3 Ölçümleri)

Varsayılan tekil geçiş ayarlarıyla (`nomist=[1B]`, `chen=[0B]`, `ntemps=1`, `maxsteps=5000`, `nthin=5`):

| Model Türü | Tek Geçiş (TESS yüksek S/N) | Tek Geçiş (Yer Tabanlı) | 20 Geçişlik Batch (`workers=4`) | 100 Geçişlik Batch (`workers=5`) |
| :--- | :---: | :---: | :---: | :---: |
| **Dairesel** (`circular=[1B]`, 11 serbest param.) | **2–4 dk** | **3–6 dk** | ~15–25 dk | ~1.0–1.5 saat |
| **Dışmerkezli** (`circular=[0B]`, `novcve=[1B]`, 14 serbest param.) | **7–12 dk** | **10–25 dk** | ~45–75 dk | ~3.5–5.5 saat |

> **Not:** 12–16+ mantıksal çekirdekli sistemlerde en uygun `--workers` değerini görmek için önce küçük bir partiyle (`--batch-size 4`) deneme yapın (GDL worker'larında CPU çekişmesini önlemek için `OMP_NUM_THREADS=1` otomatik ayarlanır). Ticari IDL ayrıca `--nthreads` ile çoklu iş parçacığı destekler. MIST açık bırakılırsa (`--use-mist`) veya paralel temperleme (`--ntemps 8`) açılırsa tekil geçiş süreleri **2–8×** uzar.

---

## 5. Dikkat Edilmesi Gerekenler ve Senaryoya Göre Ayar Rehberi

Büyük bir toplu modelleme başlatmadan veya varsayılan bayrakları değiştirmeden önce, kendi projenizin aşağıdaki senaryolardan hangisine uyduğunu kontrol edin. Bu repodaki varsayılan ayarlar **tekil geçiş zamanlaması (TTV / O−C)** için optimize edilmiştir; farklı bir analiz yapıyorsanız ilgili ayarları buna göre değiştirin.

### Hızlı Karar Tablosu (Neyi Açmalı, Neyi Kapatmalı?)

| Üzerinde çalıştığınız senaryo | Önerilen Ayarlar | Neden / Neye Dikkat Etmeli? |
| :--- | :--- | :--- |
| **Tekil geçiş zamanlaması (TTV / $T_C$)** — literatürden yıldız prior'larınız (`rstar`, `teff`, `feh`) mevcut | **`--nomist`** (`nomist=[1B]`) açık kalsın, **`logp`** sabit (`width = 0`), **`tc`** serbest (prior yok) | MIST izokronlarının yıldız prior'larını çift saymasını ve özellikle sıcak A/F yıldızlarında yanlış evrim koluna sıçramasını önler; ayrıca koşuları 2–8× hızlandırır. |
| **Yalnızca geçiş ışık eğrisi (RV verisi yok)** — özellikle **şişmiş sıcak Jüpiterler** | **`--no-chen`** (`chen=[0B]`) + varsayılan `mpsun` koruması (veya bilinen `mpsun` değerini `.priors`'a yazın) | RV yokken `chen=[1B]`, Chen & Kipping (2017) M–R ilişkisini kullanır ve şişmiş gezegenlere gerçek dışı kahverengi cüce/yıldız kütleleri atayabilir. Diğer yandan `chen=[0B]` yapılıp kütle prior'ı verilmezse upstream `mkss.pro` bug'ı yüzünden `mpsun` serbest kalıp onlarca saniyelik yapay Roemer kayması yaratır. |
| **Global yıldız + gezegen karakterizasyonu** (çoklu geçiş + RV + SED + Gaia paralaksı) | **`--use-mist`** (`nomist=[0B]`) ve **`--ntemps 8`** açın; `logp` serbest bırakılabilir | Yıldız evrim modellerinden tutarlı kısıt almak istiyorsanız MIST açık olmalıdır. RV verisi varsa gezegen kütlesi ve $(e, \omega)$ doğrudan veriden çözülür. |
| **RV kütlesi bilinmeyen küçük, şişmemiş gezegen** (ampirik M–R tahmini özellikle isteniyorsa) | **`--use-chen`** (`chen=[1B]`) kullanabilirsiniz | Yalnızca normal kütle–yarıçap ilişkisine uyan, şişmemiş gezegenlerde güvenlidir. |
| **Dışmerkezli ($e > 0$) gezegen** (tek tek geçiş modelleme) | Mutlaka **`--eccentric --ecc-prior DEGER HATA --omega-prior DEGER HATA`** verin | Tek bir birincil geçiş (RV veya ikincil tutulma olmadan) $e$ ve $\omega$'yı kısıtlayamaz; serbest bırakılırsa gerçek değerden çok uzağa savrulur. `--eccentric` ayrıca `novcve=[1B]` ayarını açar. |
| **Uzun pozlama süreli (Long Cadence)** veriler (Kepler 29.4 dk, TESS 10/30 dk FFI) | Mutlaka **`--exptime <dakika>`** (ve gerekirse `--ninterp`) verin | Uzun pozlama kaynaklı giriş/çıkış yayılmasının $b$, $R_p/R_*$ ve geçiş süresini bozmasını engeller. TESS 2 dk ve hızlı yer tabanlı verilerde gerekmez. |

### Astrofiziksel ve Veri Odaklı Önemli Kontroller

- **MIST (`nomist=[1B]` vs. `nomist=[0B]`):** Özellikle sıcak yıldızlarda (ör. $T_{\rm eff} \gtrsim 7000\text{ K}$ A/F yıldızları) veya `.priors` dosyasında zaten sıkı `rstar`, `teff`, `feh` prior'ları verdiyseniz `ntemps=1` ile MIST açarken dikkatli olun — MIST yanlış bir evrim koluna kilitlenip $T_{\rm eff}$'yi binlerce Kelvin kaydırabilir, bu da kenar kararması ($u_1, u_2$) ve yıldız yoğunluğunu ($\rho_*$) bozar.
- **Gezegen kütlesi koruması (`chen=[0B]` + `mpsun`):** Gezegen kütlesi RV literatüründen biliniyorsa `.priors` dosyanıza `mpsun <M_p/M_sun> <hata>` eklemeniz yeterlidir (koruma bunu otomatik algılar ve dokunmaz). Kütlesi bilinmiyorsa ve `--no-chen` ile çalışıyorsanız `fit_transit_single.pro`, orijinal `.priors` dosyanıza dokunmadan çıktı klasöründeki `_runtime_*.priors` kopyasına otomatik **`mpsun 1e-6 0`** (ihmal edilebilir kütle; `exofast_chi2v2.pro` içinde sıfıra bölme hatası olmaması için tam `0` değil) ekler.
- **`tc` ile `tco` sütunlarını karıştırmayın (Roemer ışık-zamanı gecikmesi):** EXOFASTv2 hem **`tc`** (baryosentrik, Roemer düzeltilmiş) hem **`tco`** (gözlenen, yörünge ışık-zamanı gecikmesi dahil) verir. Büyük kütleli veya kısa dönemli gezegenlerde aralarında **10–30+ saniye** fark olabilir. O−C diyagramınızda tek bir tanımı tutarlı kullanın; eski gözlemsel kataloglar veya EXOFASTv1 tablolarıyla karşılaştırma yaparken `tco` sütununu kontrol edin.
- **Dönem kayması (`exofast_recenter`):** EXOFASTv2 bazen `tc_0` çıktısını tam yörünge dönemi katı kadar kaydırabilir. `--period` (veya `config.yaml` içinde `period_days`) tanımladığınızda `qc` ve `export` adımları `tc` ve `tco`'yu otomatik olarak veri penceresindeki gerçek epoka hizalar.
- **Gürültülü veya kısmi geçişler:** Eksik giriş/çıkış veya yüksek fotometrik saçılma, fiti teğet (grazing: yüksek $b$, şişmiş $R_p/R_*$) çözümlere itebilir veya `maxtime` içinde $R_z < 1.01$ eşiğine ulaşmasını engelleyebilir. TTV analizine almadan önce `qc_summary.csv` bayraklarını ve `*.qc_plot.png` grafiklerini mutlaka inceleyin.

### GDL v1.1+ Kullanıcıları İçin Teknik Notlar (Otomatik Yönetilir)

| GDL v1.1+ Farkı / Sorunu | Bu Repodaki Çözüm (EXOFASTv2'ye Dokunmadan) |
| :--- | :--- |
| `cmsave` eksikliği (`cmsvlib` kurulu değil) | `gdl_shims.pro` GDL v1.1+ yerel `save` komutunu sarar |
| Tek elemanlı struct'larda `findvariable` `SIZE()` farkı | `gdl_shims.pro` içinde `size(..., /type)` uyumlu sürüm |
| GDL'in çok sayfalı `.ps`'leri `.1.ps`/`.2.ps` bölmesi yüzünden `exofast_fixps` çökmesi | `gdl_shims.pro` içinde `file_test(psname)` koruması |
| 32-bit `RANDOMU == 1.0` kaynaklı nadir (~%2) `Subscript out of range` çökmesi (`exofast_demcpt_multi.pro:432`) | `batch_exofastv2.py` bu çökmede otomatik yeniden dener (`--retries 2`). **Büyük GDL partileri için önerilir:** 1 satırlık yamayı yerel klonunuza bir kez uygulayın: `git -C /yol/EXOFASTv2 apply patches/exofast_demcpt_multi_randomu.patch` |
| `<5%` erken yakınsamada `.log` dosyasında `Rz=10, Tz=0` kalması | `parse_log_status` gerçek son `Rz`/`Tz` değerini `_engine_stdout.log` içinden okur |

---

## 6. Çıktı Dosyaları Nelerdir ve Nereye Gider?

Girdi klasörünüze (`--data-dir`) **tek bir dosya bile yazılmaz**. Tüm çıktılar `--out-dir` altında düzenli biçimde toplanır:

```text
<out-dir>/
├── manifest.json                         # `prepare` adımının ürettiği tüm geçiş envanteri
├── qc_summary.csv                        # Yakınsama (Rz, Tz), Rp/R*, b, RMS (ppt), bayraklar
├── <Hedef>_midtransit_times.txt          # Kronolojik TSV (tc & tco + asimetrik 1-sigma hatalar)
├── <Hedef>_midtransit_times.csv          # Aynı tablonun CSV sürümü
└── runs/<transit_id>/
    ├── nYYYYMMDD.BAND.TEL.dat            # EXOFASTv2'ye verilen temizlenmiş ışık eğrisi kopyası
    ├── _run_transit.pro                  # Çalıştırılan tam GDL/IDL komutu (tekrarlanabilir)
    ├── _runtime_<prior>.priors           # Çalışma anı prior kopyası (koruma eklendiyse)
    ├── _engine_stdout.log                # Ham GDL/IDL stdout + stderr çıktısı
    ├── <Hedef>.log                       # EXOFASTv2 log dosyası
    ├── <Hedef>.median.csv                # Tüm parametrelerin medyan ve asimetrik belirsizlikleri
    ├── <Hedef>.transits.csv              # Sayısal olarak çözülen geçiş zamanları (T_T), derinlik, b
    ├── <Hedef>.mcmc.idl                  # Kaydedilmiş MCMC zincirleri
    ├── <Hedef>.qc_plot.png               # Geçiş fiti + O-C artıklar kontrol grafiği
    └── modelfiles/                       # Model eğrisi ve artıklar metin dosyaları
```

---

## 7. Birim Testleri Çalıştırma

EXOFASTv2 veya GDL kurulu olmasa bile Python boru hattını doğrulayabilirsiniz:

```bash
python -m unittest discover -s tests -v
```

---

## Atıf ve Lisans

- Bu sarmalayıcı repo [MIT Lisansı](LICENSE) ile yayınlanmıştır.
- `gdl_shims.pro` içindeki iki GDL uyumluluk rutini (`findvariable`, `exofast_fixps`) ve [`patches/exofast_demcpt_multi_randomu.patch`](patches/exofast_demcpt_multi_randomu.patch) yaması, upstream **EXOFASTv2** deposundan **BSD 3-Clause Lisansı** ile uyarlanmıştır — bkz. [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
- Tüm geçiş fiziği ve MCMC modellemesi **EXOFASTv2** ([`jdeast/EXOFASTv2`](https://github.com/jdeast/EXOFASTv2)) tarafından gerçekleştirilir. Bu sistemi kullanan yayınlarda **Eastman et al. (2019), *EXOFASTv2: A public, generalized, publication-quality exoplanet modeling code*** (`arXiv:1907.09480`) makalesine atıf yapınız.
