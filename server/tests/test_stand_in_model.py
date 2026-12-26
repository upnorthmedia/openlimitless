from collections.abc import Callable
from urllib.parse import urlsplit

from stand_in_model import StandInModel

from openlimitless import llm


def test_the_model_client_reaches_the_stand_in_at_its_bound_address(choose: Callable[..., None]) -> None:
    class Answer(llm.Shape):
        text: str

    with StandInModel(lambda text: {"text": f"Heard: {text}"}) as stand_in:
        url = urlsplit(stand_in.url)
        assert (url.hostname, url.port) == stand_in.server.server_address
        choose(provider="local", url=stand_in.url, model="stand-in")

        answer = llm.LocalModel().write("Repeat the words.", "test words", Answer, within=2)
        assert answer.text == "Heard: test words"
        assert stand_in.texts == ["test words"]
