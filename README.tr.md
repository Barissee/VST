<img src="docs/icon.png" width="96" align="right" alt="VST simgesi">

# VST – Video Speech Translator

**İngilizce videoları Türkçe, Almanca, İspanyolca ve 18 dilde daha izle.** VST, İngilizce bir videoyu
dinleyen, çeviren ve seslendiren bir Mac uygulamasıdır. Her şey kendi Mac'inde işlenir: abonelik yok, bulut yok.

[English](README.md)

![VST bir video üzerinde çalışırken](docs/screenshot.jpg)

## Neler yapar

- YouTube bağlantısı ya da Mac'indeki bir video dosyasıyla çalışır
- Konuşmayı tanır, çevirir ve yeni bir ses oluşturur
- Seslendirmeden önce çeviriyi kontrol edip düzeltmene izin verir
- Orijinale benzeyen bir ses, standart ses ya da kendi ses örneğini kullanır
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

- Apple çipli bir Mac (M1 veya daha yeni) ve macOS 14 veya daha yeni
- 16 GB bellek
- 25 GB boş alan
- Apple komut satırı araçları: `xcode-select --install`

VST şimdiye kadar yalnızca M5 çipli, 16 GB bellekli bir MacBook Pro'da denendi. Orada 3 dakikalık bir
video yaklaşık 4,5 dakika sürdü.

## Kurulum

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

## Lütfen dürüst kullan

- Yalnızca kullanma hakkın olan videoları kullan. YouTube'un koşulları indirmeye genellikle izin vermez.
- VST sesleri taklit edebilir. Bunu yalnızca konuşan kişinin izniyle yap ve sesin yapay zekâ ile
  oluşturulduğunu belirt.
- Çeviride hatalar olabilir. Tıbbi, hukuki veya başka önemli konularda çeviriye güvenme.

## Lisans

VST'nin kendi kodu: [MIT](LICENSE). Modellerin ve araçların kendi lisansları vardır, bkz.
[THIRD_PARTY.md](THIRD_PARTY.md).
