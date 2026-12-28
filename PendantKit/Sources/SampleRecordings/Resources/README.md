What the app shows to somebody who has no pendant and no server. Every voice is computer-generated. Nobody was recorded.

- `kitchen` and `garage` are the conversations in `server/tests/fixtures`, whose README says how they were made. The voices are from [Kokoro 82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache 2.0). The last recording is the simulated pendant's own speech, and `quiet` is 8 seconds of faint noise from ffmpeg, in which nobody speaks.
- `samples.json` holds what a server would have answered. The words are the scripts the voices read, the times are what the server's own engine heard, and the titles, summaries and answers are written by hand.

`.opuspackets` holds the packets, each after its length as two bytes, little-endian.
