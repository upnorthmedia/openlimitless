"""Models that come from Hugging Face as single files, each fixed to one version."""


def model_file(repository: str, file: str, revision: str) -> str:
    """Where the file is on disk. It is downloaded the first time."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        # Asking only for what is on disk keeps a server that has its models from calling out.
        return hf_hub_download(repository, file, revision=revision, local_files_only=True)
    except LocalEntryNotFoundError:
        return hf_hub_download(repository, file, revision=revision)
