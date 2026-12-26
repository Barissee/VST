# Third-party software and models

This repository contains only VST's own code. `install.sh` (Mac) and `install.ps1` (Windows)
download the parts below from their publishers to your computer. Each one has its own license, and you accept it by using that part.

| Part | Used for | License |
|---|---|---|
| [Whisper large-v3 (MLX)](https://huggingface.co/mlx-community/whisper-large-v3-mlx) | speech recognition | MIT |
| [WhisperX](https://github.com/m-bain/whisperX) (Windows) | speech recognition | BSD-2-Clause |
| [Whisper large-v3 (CTranslate2)](https://huggingface.co/Systran/faster-whisper-large-v3) (Windows) | speech recognition | MIT |
| [TranslateGemma 12B or 27B](https://ollama.com/library/translategemma) | translation | [Gemma Terms of Use](https://ai.google.dev/gemma/terms) |
| [Chatterbox Multilingual](https://huggingface.co/ResembleAI/chatterbox) | New voice | MIT |
| [Ollama](https://github.com/ollama/ollama) | runs the translation model | MIT |
| [FFmpeg](https://ffmpeg.org) (builds by [Martin Riedl](https://ffmpeg.martin-riedl.de) and [Gyan Doshi](https://www.gyan.dev/ffmpeg/builds/)) | video and audio | GPL |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | YouTube links | Unlicense |
| [pywebview](https://github.com/r0x0r/pywebview) (Windows) | the app window | BSD-3-Clause |
| [uv](https://github.com/astral-sh/uv) | installs Python and packages | MIT or Apache-2.0 |

The Python packages are listed in `app.lock` and `tts.lock`, for Windows in `windows/`. On Windows they
include NVIDIA's CUDA libraries, which have NVIDIA's own license. Most use permissive licenses;
`pykakasi`, which Chatterbox needs, is GPL-3.0-or-later.
