Computer-generated voices, for the tests of speaker labels, of the vocabulary and of the page to read aloud. Nobody was recorded.

- `kitchen`: Emma and Adam, 26 seconds, six turns.
- `garage`: Adam and Bella, 19 seconds, four turns. Adam is the same voice saying other words.
- `invoice`: Bella, 4 seconds: "Please ask Tavrin about the invoice. Tavrin will be at the office on Monday." Tavrin is a made-up name, spoken as /ˈtævrɪn/.
- `moving`: Heart and Adam, 7 seconds: "Anjali is moving to Oskeva Lane in March. Then we need Kowalczyk's ladder back." Oskeva is a made-up name, spoken as /ɑˈskeɪvə/.
- `party`: the lines of `kitchen` and Bella's two from `garage`, 31 seconds. She begins a second before Emma is done, from 11.6 to 15.8 and from 23.4 to 27.9 seconds, and Adam begins a second before she is. She says "Okay, no problem." once more from 17.1 to 18.4 seconds, while he goes on.
- `page`: Adam, 42 seconds: the page that `wordfob read-aloud` shows, with faint noise under it.

The voices are `bf_emma`, `am_adam`, `af_bella` and `af_heart` of [Kokoro 82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache 2.0). In the conversations each line was spoken by itself and set 0.45 seconds after the one before with faint noise under it all. Everything was encoded with libopus as the pendant does: 16 kHz mono, 16 kbit/s, 20 ms packets, low delay.

`.opuspackets` holds the packets, each after its length as two bytes, little-endian. `.json` says who speaks when.

`long_show.txt` is made up and written only, without sound: 343 lines from a long video of a visit to a homestead, with a call from somebody at home in the middle of it and talk at home after it. Only its first lines say that it is a video. Each line has who really spoke (`played` or `here`) and the voice the server made of it.

`dots-scribe.json` holds what dots.scribe-mini wrote for some of this: each line, its start and end in milliseconds, and the number of its speaker. `seconds` says how much sound it was, with silences taken out. The parts of `party` are those the server makes when a part is 15 seconds at most.
