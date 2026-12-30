# Third-party notices

## Omi

The pendant's message numbers, connection sequence and fragment handling follow Omi's Limitless support (https://github.com/BasedHardware/omi). So does what Apple's accessory setup sheet looks for.

```
MIT License

Copyright (c) 2024 Based Hardware Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Bekko Embedding

The server's image holds bekko-embedding-v1-a8m (https://huggingface.co/hotchpotch/bekko-embedding-v1-a8m), the model that search by meaning uses, unchanged. Its author, Yuichi Tateno, publishes it under the MIT License.

## wordfreq

The server's image holds wordfreq (https://github.com/rspeer/wordfreq) by Robyn Speer, unchanged, which knows how common a word is. The code is under the Apache License 2.0 and the word lists under the Creative Commons Attribution-ShareAlike 4.0 License (https://creativecommons.org/licenses/by-sa/4.0/). They draw on Google Books Ngrams (http://books.google.com/ngrams), OpenSubtitles, Wikipedia and the freely available SUBTLEX lists by Marc Brysbaert and others (http://crr.ugent.be/programs-data/subtitle-frequencies), among other sources, all named in the package.

## speech.cpp and ggml

The server's image holds one library built from [a branch](https://github.com/nemoramo/speech.cpp/tree/12b82bf7c4b58b5f62490d011788e8999cf45cb4) of speech.cpp (https://github.com/nyosegawa/speech.cpp), with ggml (https://github.com/ggml-org/ggml) in it, unchanged. It runs dots.scribe-mini.

```
MIT License

Copyright (c) 2026 Sakasegawa
Copyright (c) 2023-2026 The ggml authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## dots.scribe-mini

The two files in `server/src/wordfob/recordings/dots_prompts` are what dots.scribe-mini (https://huggingface.co/dots-studio/dots.scribe-mini) was taught to be asked with, copied from its maker's page. They are under the Apache License 2.0, like the model, which a server downloads from there.

## Radio Canada

The two font files in `design/fonts` are cut from Radio Canada 2.104 (https://github.com/cbcrc/radiocanadafonts), Copyright 2019 The Radio-Canada Project Authors, to the characters listed in `design/tokens.css` and to weights 400 to 600. The iPhone app has the Regular, SemiBold and Bold files of the same version in `App/Pendant/Look/Fonts`, unchanged. All of them stay under the SIL Open Font License 1.1, which is in `design/fonts/OFL.txt`.

## Preact

The web app runs on Preact (https://github.com/preactjs/preact), under the MIT License, Copyright (c) 2015-present Jason Miller. The server gives its full text at `/assets/licenses.md`.

## Lucide

The web app's icons are copied from Lucide (https://lucide.dev), under the ISC License, Copyright (c) Lucide Icons and Contributors. Some come from Feather, under the MIT License, Copyright (c) Cole Bemis. Both texts are in `web/src/icon-licenses.txt`, and the server gives them at `/assets/icon-licenses.txt`.

## Earshot

The files in `PendantKit/Tests/PendantKitTests/Fixtures` come from Earshot (https://github.com/nickpending/earshot). Its field notes also informed the message decoding.

```
MIT License

Copyright (c) 2026 Rudy Ruiz

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```
