Two short conversations between computer-generated voices, for the tests of speaker labels. Nobody was recorded.

- `kitchen`: Emma and Adam, 26 seconds, six turns.
- `garage`: Adam and Bella, 19 seconds, four turns. Adam is the same voice saying other words.

The voices are `bf_emma`, `am_adam` and `af_bella` of [Kokoro 82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache 2.0). Each line was spoken by itself, set 0.45 seconds after the one before with faint noise under it all, and encoded with libopus as the pendant does: 16 kHz mono, 16 kbit/s, 20 ms packets, low delay.

`.opuspackets` holds the packets, each after its length as two bytes, little-endian. `.json` says who speaks when.
