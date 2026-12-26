<img src="docs/icon.png" width="96" align="right" alt="VST simgesi">

# VST – Video Speech Translator

**İngilizce videoları Türkçe, Almanca, İspanyolca ve 18 dilde daha izle.** VST, İngilizce bir videoyu
dinleyen, çeviren ve seslendiren bir Mac ve Windows uygulamasıdır. Her şey kendi bilgisayarında işlenir:
abonelik yok, bulut yok.

[English](README.md)

| Windows | Mac |
|---|---|
| ![VST, Windows'ta bir video üzerinde çalışırken](docs/screenshot-windows.tr.jpg) | ![VST, Mac'te bir video üzerinde çalışırken](docs/screenshot.jpg) |

## Neler yapar

- YouTube bağlantısı ya da bilgisayarındaki bir video dosyasıyla çalışır
- Konuşmayı tanır, çevirir ve yeni bir ses oluşturur
- Seslendirmeden önce çeviriyi kontrol edip düzeltmene izin verir
- En fazla 6 konuşmacıyı ayırt eder ve her birine kendi sesine benzeyen bir ses verir
- İstersen standart ses ya da kendi ses örneğini kullanır
- Çevrilen cümle daha uzun sürdüğünde görüntüyü yavaşlatabilir
- Videoyu iki ses kanalı ve çevrilmiş altyazıyla kaydeder
- Her video için birden fazla dili saklar, diller arasında geçiş yapılabilir
- İlerlemeyi, kalan süreyi ve işlemci çekirdeklerinin durumunu gösterir
- Arayüz Türkçe, İngilizce ve Almanca

## Diller

Video İngilizce olmalıdır. VST şu dillere çevirir: Almanca, Arapça, Çince, Danca, Felemenkçe, Fince,
Fransızca, Hintçe, İspanyolca, İsveççe, İtalyanca, Japonca, Korece, Lehçe, Malayca, Norveççe,
Portekizce, Rusça, Svahili, Türkçe ve Yunanca. Bütün diller aynı modelleri kullanır, ek indirme gerekmez.

Video eklemeden önce dili **Çeviri dili** bölümünden seç. Aynı videoyu bir dilde daha istersen videoyu aç
ve **Başka dil** bölümünü kullan.

En iyi denenen dil Türkçedir. Diğer diller yalnızca birer kısa metinle denendi: bir konuşma tanıma
programı hepsinde oluşturulan sesi anladı. Videoyu paylaşmadan önce çeviriyi kontrol et.

## Gerekenler

| | Mac | Windows |
|---|---|---|
| Bilgisayar | Apple çipi (M1 veya daha yeni) | 64 bit Intel veya AMD, en az 8 GB bellekli NVIDIA ekran kartı |
| Sistem | macOS 14 veya daha yeni | Windows 10 (sürüm 2004) veya daha yeni |
| Bellek | 16 GB | 16 GB |
| Boş alan | 25 GB | 35 GB (büyük çeviri modeliyle 45 GB) |
| Ayrıca | Apple komut satırı araçları: `xcode-select --install` | güncel NVIDIA sürücüsü |

VST şimdiye kadar yalnızca iki bilgisayarda denendi: 3 dakikalık bir videonun yaklaşık 4,5 dakika sürdüğü
M5 çipli, 16 GB bellekli bir MacBook Pro ve RTX 5070 Ti ile RTX 5070 kartlı bir Windows 11 bilgisayar.

## Mac'e kurulum

Bu depoyu indir, klasöründe Terminal'i aç ve şunu çalıştır:

```bash
bash install.sh
```

Yaklaşık 16 GB indirilir, çoğu yapay zekâ modelidir. Yarıda kalırsa yeniden çalıştır: biten bölümler
atlanır. Sonunda **VST**, kullanıcı klasörünün içindeki `Applications` (Uygulamalar) klasöründe olur.
Program ve videoların `~/video-tr` klasöründedir. Lütfen bu klasörü taşıma.

Her şeyin çalıştığını denemek için:

```bash
~/video-tr/env-app/bin/python ~/video-tr/app/selbsttest.py
```

**Kaldırma:** `~/video-tr` klasörünü ve `~/Applications/VST.app` uygulamasını sil. Hazır videoların
`~/video-tr/projekte` içindedir, önce onları kaydet.

## Windows'a kurulum

1. Bu sayfanın üstünde **Code → Download ZIP** seçeneğine tıkla ve dosyayı aç (ZIP'ten çıkar).
2. Çıkan klasördeki `install.cmd` dosyasına çift tıkla. Windows bilinmeyen yayıncı uyarısı verirse bunun
   nedeni dosyanın imzalı olmamasıdır.

Yaklaşık 20 GB indirilir, çoğu yapay zekâ modelidir. 24 GB veya daha fazla grafik belleği olan
bilgisayarlar daha büyük bir çeviri modeli alır, orada yaklaşık 30 GB indirilir. Yarıda kalırsa yeniden
çalıştır: biten bölümler atlanır. Sonunda **VST** masaüstünde ve Başlat menüsünde olur. Program ve
videoların, kullanıcı klasöründeki `video-tr` klasöründedir. Lütfen bu klasörü taşıma.

Her şeyin çalıştığını denemek için PowerShell'de şunu çalıştır:

```powershell
& "$HOME\video-tr\env-app\Scripts\python.exe" "$HOME\video-tr\app\selbsttest.py"
```

**Kaldırma:** `video-tr` klasörünü ve iki **VST** kısayolunu sil. Hazır videoların `video-tr\projekte`
içindedir, önce onları kaydet.

## Lütfen dürüst kullan

- Yalnızca kullanma hakkın olan videoları kullan. YouTube'un koşulları indirmeye genellikle izin vermez.
- VST sesleri taklit edebilir. Bunu yalnızca konuşan kişinin izniyle yap ve sesin yapay zekâ ile
  oluşturulduğunu belirt.
- Çeviride hatalar olabilir. Tıbbi, hukuki veya başka önemli konularda çeviriye güvenme.

## Lisans

VST'nin kendi kodu: [MIT](LICENSE). Modellerin ve araçların kendi lisansları vardır, bkz.
[THIRD_PARTY.md](THIRD_PARTY.md).
