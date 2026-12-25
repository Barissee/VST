# Third-party software and models

This repository contains only VST's own code. `install.sh` downloads the parts below from their
publishers to your Mac. Each one has its own license, and you accept it by using that part.

| Part | Used for | License |
|---|---|---|
| [Whisper large-v3 (MLX)](https://huggingface.co/mlx-community/whisper-large-v3-mlx) | speech recognition | MIT |
| [TranslateGemma 12B](https://ollama.com/library/translategemma) | translation | [Gemma Terms of Use](https://ai.google.dev/gemma/terms) |
| [Chatterbox Multilingual](https://huggingface.co/ResembleAI/chatterbox) | Turkish voice | MIT |
| [Ollama](https://github.com/ollama/ollama) | runs the translation model | MIT |
| [FFmpeg](https://ffmpeg.org) ([build by Martin Riedl](https://ffmpeg.martin-riedl.de)) | video and audio | GPL |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | YouTube links | Unlicense |
| [uv](https://github.com/astral-sh/uv) | installs Python and packages | MIT or Apache-2.0 |

The Python packages are listed in `app.lock` and `tts.lock`. Most use permissive licenses;
`pykakasi`, which Chatterbox needs, is GPL-3.0-or-later.
