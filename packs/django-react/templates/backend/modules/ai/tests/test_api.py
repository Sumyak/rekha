import pytest

from modules.ai import api
from modules.ai.adapters import FakeModelAdapter, LiveSettings, ModelAdapter

LIVE = '[jobs]\nsummarise = 1\n\n[settings.summarise]\nmodel = "model-a"\ntemperature = 0.2\ntools = ["lookup"]\n'


def test_a_job_with_no_live_version_cannot_run(tmp_path):
    live = tmp_path / "live.toml"
    live.write_text("[jobs]\n")
    with pytest.raises(api.JobNotLive, match="no live version"):
        api.live_version("summarise", live)


def test_the_live_version_is_read_from_live_toml(tmp_path):
    live = tmp_path / "live.toml"
    live.write_text("[jobs]\nsummarise = 3\n")
    assert api.live_version("summarise", live) == 3


def test_the_live_settings_are_read_from_live_toml(tmp_path):
    live = tmp_path / "live.toml"
    live.write_text(LIVE)
    assert api.live_settings("summarise", live) == LiveSettings(model="model-a", temperature=0.2, tools=("lookup",))


@pytest.mark.parametrize(
    "settings",
    ["", "\n[settings.summarise]\ntemperature = 0\n", '\n[settings.summarise]\nmodel = "m"\ntemperature = "hot"\n'],
)
def test_a_job_without_usable_live_settings_cannot_run(tmp_path, settings):
    live = tmp_path / "live.toml"
    live.write_text("[jobs]\nsummarise = 1\n" + settings)
    with pytest.raises(api.JobNotLive, match="live settings"):
        api.live_settings("summarise", live)


def test_a_prompt_is_read_by_job_and_version(tmp_path):
    (tmp_path / "summarise").mkdir()
    (tmp_path / "summarise" / "v2.md").write_text("Summarise the text.")
    assert api.load_prompt("summarise", 2, tmp_path) == "Summarise the text."


@pytest.mark.parametrize("job", ["../etc", "Bad", "a/b", ""])
def test_a_job_name_cannot_reach_other_folders(job, tmp_path):
    with pytest.raises(ValueError, match="isn't a job name"):
        api.load_prompt(job, 1, tmp_path)


def test_run_uses_the_live_prompt_and_the_fake_adapter_in_the_tests(monkeypatch, tmp_path):
    (tmp_path / "summarise").mkdir()
    (tmp_path / "summarise" / "v1.md").write_text("Summarise.")
    live = tmp_path / "live.toml"
    live.write_text(LIVE)
    monkeypatch.setattr(api, "PROMPTS_DIR", tmp_path)
    monkeypatch.setattr(api, "LIVE_FILE", live)
    assert api.run("summarise", "hello") == "[fake reply to: hello]"
    assert isinstance(ModelAdapter.build(), FakeModelAdapter)


def test_run_passes_the_live_settings_to_the_model(monkeypatch, tmp_path):
    (tmp_path / "summarise").mkdir()
    (tmp_path / "summarise" / "v1.md").write_text("Summarise.")
    live = tmp_path / "live.toml"
    live.write_text(LIVE)
    monkeypatch.setattr(api, "PROMPTS_DIR", tmp_path)
    monkeypatch.setattr(api, "LIVE_FILE", live)
    seen: list[LiveSettings] = []
    monkeypatch.setattr(FakeModelAdapter, "complete", lambda self, prompt, text, settings: seen.append(settings) or "")
    api.run("summarise", "hello")
    assert seen == [LiveSettings(model="model-a", temperature=0.2, tools=("lookup",))]


def test_run_refuses_a_job_that_is_not_live(monkeypatch, tmp_path):
    live = tmp_path / "live.toml"
    live.write_text("[jobs]\n")
    monkeypatch.setattr(api, "LIVE_FILE", live)
    with pytest.raises(api.JobNotLive):
        api.run("summarise", "hello")


def test_the_real_adapter_says_where_to_connect_a_provider():
    with pytest.raises(NotImplementedError, match="only place its package"):
        ModelAdapter().complete("p", "t", LiveSettings(model="m", temperature=0))
