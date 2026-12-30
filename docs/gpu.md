# Transcribing on an NVIDIA GPU

The server needs no GPU. With one, the [engine](transcription.md) you use decides how it is shared:

- **Cohere Transcribe**, the default, uses it through Vulkan, with the published image: [below](#cohere-transcribe).
- **Whisper** uses it through CUDA, with an image your computer builds: [further down](#whisper).
- **Parakeet** and **dots.scribe-mini** do not use one.

Both ways need Docker with the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), on Linux x64. `docker info` lists `nvidia` under Runtimes when it is set up.

## Cohere Transcribe

```sh
docker compose --file compose.yaml --file compose.vulkan.yaml up --detach --wait
```

Use the same two files after `git pull` to update, and put `pull` before `up` once to fetch the new image. No line in `.env` is needed: without one for the engine or a Whisper model, the server uses Cohere Transcribe, and `compose.vulkan.yaml` tells it to use the GPU. If yours names Whisper or Parakeet, that engine stays and runs on the CPU, because neither can use Vulkan. For Whisper on the GPU, start with [`compose.gpu.yaml`](#whisper) instead.

If the worker finds no GPU, transcripts fail and say `Vulkan finds no graphics card here`. Mend it, or start the server without `compose.vulkan.yaml`, and run `docker compose exec worker wordfob retry-transcripts`.

Whisper still listens for the [names on your word list](transcription.md#how-the-other-engines-get-your-names), and it does so on the CPU.

In Docker, Nano transcribed 235 seconds of the simulated pendant's speech in 4.5 seconds, from the upload to the finished transcript, and wrote the same words as on the CPU. That was on an NVIDIA GeForce GTX 1080 from 2016, with driver 580.105. The large model has not been tried in Docker with a GPU.

The table is from the engine alone, outside Docker, on a public meeting. It compares the same GPU with the same Linux PC's AMD Ryzen 9 7900X:

| | On the GPU | On one CPU thread | On four |
| --- | --- | --- | --- |
| Nano | 55 times real time | 9 times | 28 times |
| Large | 25 times real time | 2 times | 4 times |

Nano took about 0.7 GB of the GPU's memory, and large 2.5 GB.

## Whisper

`compose.gpu.yaml` gives the worker one NVIDIA GPU and adds NVIDIA's CUDA 12 and cuDNN libraries to its image. The published image leaves those out, so this builds the server on your computer, from the files you cloned.

### What it needs

- NVIDIA's driver, [525.60.13 or later](https://docs.nvidia.com/cuda/archive/12.9.2/cuda-toolkit-release-notes/index.html). Only 580.105 has been tried here. The CUDA 12 libraries come in the image.
- Free GPU memory. `large-v3-turbo` in `float32` took about 3.6 GB.
- About 6 GB of disk for the image, and 1.6 GB for `large-v3-turbo`.

### Start it

Put the engine and the model in `.env`:

```sh
WORDFOB_TRANSCRIBE_ENGINE=faster-whisper
WORDFOB_TRANSCRIBE_MODEL=large-v3-turbo
```

Then:

```sh
docker compose --file compose.yaml --file compose.gpu.yaml up --build --detach --wait
```

The first build takes a while. Use the same command after `git pull` to update.

The first recording downloads the model. While one is being transcribed, `nvidia-smi` on the computer lists the worker's `python3` with its GPU memory.

Without a line for the engine, this file chooses Whisper by itself. Only Whisper uses the GPU this way. With another engine, that engine stays on the CPU but Whisper checks the names on the GPU.

The model runs in `float16`. GPUs from before Volta, such as the GTX 10 series, have no fast `float16`, so there it runs in `float32` and the worker's log says so. `WORDFOB_TRANSCRIBE_COMPUTE_TYPE` in `.env` chooses another type.

A long recording keeps the GPU fully busy until it is done, and other programs on that GPU slow down meanwhile.

### Measured speed

`large-v3-turbo` on the simulated pendant's speech, on one Linux PC, with the worker held to 4 CPU cores and 4 GB of memory. The times include decoding it but not loading the model. The longer recording is the 11.74 seconds of speech five times over.

| Runs on | Type | 11.74 s of speech | 58.70 s of speech |
| --- | --- | --- | --- |
| NVIDIA GeForce GTX 1080, 8 GB, from 2016 | `float32` | 2.3 s, 5.1 times real time | 15.4 s, 3.8 times real time |
| AMD Ryzen 9 7900X, 4 threads | `int8` | 7.0 s, 1.7 times real time | 30.4 s, 1.9 times real time |

The CPU times are with `OMP_NUM_THREADS=4`. The server uses one thread unless `.env` says otherwise.

Loading the model took 3 to 4 seconds on the GPU and 2 on the CPU, once for each start of the worker. Other programs were using about a tenth of the GPU.

Every run heard coffee, dentist and Friday, and its word times rose from 0 and stayed inside the audio. The recordings went from stored pages to a transcript through `compose.yaml` and `compose.gpu.yaml` as they are here, on driver 580.105 and Container Toolkit 1.20.1.

No GPU that has `float16` has been tried yet.
