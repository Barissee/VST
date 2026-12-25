<img src="docs/icon.png" width="96" align="right" alt="VST icon">

# VST – Video Speech Translator

**Watch English videos in Turkish, German, Spanish and 18 other languages.** VST is a Mac app that
listens to an English video, translates it and speaks the translation. Everything is processed on your
own Mac: no subscription, no cloud.

[Türkçe](README.tr.md)

![VST while it is working on a video](docs/screenshot.jpg)

## What it does

- Takes a YouTube link or a video file from your Mac
- Recognizes the speech, translates it and creates a new voice
- Lets you check and correct the translation before the voice is made
- Uses a voice similar to the original, a standard voice or your own sample
- Can slow down the picture where the translated sentence needs more time
- Saves the video with both sound tracks and translated subtitles
- Keeps several languages per video, so you can switch between them
- Shows progress, remaining time and what each CPU core is doing
- Interface in Turkish, English and German

## Languages

The video has to be in English. VST translates into Arabic, Chinese, Danish, Dutch, Finnish, French,
German, Greek, Hindi, Italian, Japanese, Korean, Malay, Norwegian, Polish, Portuguese, Russian,
Spanish, Swahili, Swedish and Turkish. All languages use the same models, so there is nothing extra to
download.

Choose the language under **Translate into** before you add a video. To get the same video in one more
language, open it and use **Another language**.

Turkish is the best tested language. The others were only checked with one short text each: a speech
recognizer understood the generated voice in all of them. Please review the translation before you share a
video.

## What you need

- A Mac with Apple silicon (M1 or newer) and macOS 14 or newer
- 16 GB memory
- 25 GB free space
- Apple's command line tools: `xcode-select --install`

So far VST has only been tested on a MacBook Pro with M5 and 16 GB. There, a 3-minute clip took about
4.5 minutes.

## Install

Download this repository, open Terminal in its folder and run:

```bash
bash install.sh
```

This downloads about 16 GB, mostly AI models. If it stops, run it again: finished parts are skipped.
Afterwards **VST** is in the `Applications` folder of your home folder. The program and your videos are
in `~/video-tr`. Please don't move that folder.

To check that everything works:

```bash
~/video-tr/env-app/bin/python ~/video-tr/app/selbsttest.py
```

**Uninstall:** delete `~/video-tr` and `~/Applications/VST.app`. Your finished videos are in
`~/video-tr/projekte`, so save them first.

## Please use it fairly

- Only use videos you have the right to use. YouTube's terms usually don't allow downloads.
- VST can imitate voices. Only do that with the speaker's permission, and tell people when a voice was
  made by AI.
- Translations can contain mistakes. Don't rely on them for medical, legal or other important matters.

## How it works

| Step | Tool | File |
|---|---|---|
| Speech recognition | Whisper large-v3 (MLX) | `app/asr.py` |
| Translation | TranslateGemma 12B (Ollama) | `app/translate.py` |
| New voice | Chatterbox Multilingual | `app/tts.py`, `app/voice.py` |
| Languages | | `app/sprachen.py` |
| Picture and sound | FFmpeg | `app/strecken.py`, `app/mix.py` |
| Server and interface | FastAPI, one HTML page | `app/server.py`, `app/index.html` |
| Mac window | Swift, WebKit | `mac/VST.swift` |

The server only listens on your own Mac (`127.0.0.1`). Comments in the code are in German, and
[ANLEITUNG.txt](ANLEITUNG.txt) is a detailed German manual.

## License

VST's own code: [MIT](LICENSE). The models and tools have their own licenses, see
[THIRD_PARTY.md](THIRD_PARTY.md).
