"""What the server sends the page: the page itself, and the fragments htmx swaps in.

The fragments carry data, not layout, so each test reads the fields the page
receives. The e2e check drives the rendered page; this file does not.
"""

import base64
import html
import json
import re

import pytest

from studio.l1_entities.errors import (
    BackendBusy,
    Cancelled,
    InvalidJob,
    InvalidSetting,
    MissingPrompt,
    ReferenceExpired,
)
from studio.l1_entities.image_job import ImageResult
from studio.l1_entities.rewrite_progress import RewriteProgress
from studio.l1_entities.run_progress import RunProgress
from studio.l2_use_cases.describe_studio_use_case import StudioView
from studio.l2_use_cases.rewrite_prompt_use_case import RewriteResponse
from studio.l2_use_cases.run_image_use_case import NextRun, RunImageResponse
from studio.l3_interface_adapters.presenters.html_presenter import HtmlPresenter
from studio.l3_interface_adapters.presenters.locale import LocaleCatalog
from tests.support.fakes import fake_capabilities, fake_video_capabilities

PAGE = "<title>__NAME__</title><input value=__BACKEND__><script>const STUDIO = __STUDIO__;</script>"


def presenter():
    return HtmlPresenter(PAGE)


def studio_data(body):
    """The JSON the page reads out of the script tag, after the browser parses it."""
    found = re.search(r"const STUDIO = (.*);</script>", body)
    assert found
    return json.loads(found.group(1))


def chain_values(body):
    """The values the next image of the batch posts, after the browser reads them."""
    found = re.search(r"hx-vals='([^']*)'", body)
    assert found
    return json.loads(html.unescape(found.group(1)))


def response(next_run=None, reference=-1):
    image = ImageResult(png=b"\x89PNGdata", width=640, height=480, seed=9, steps=8)
    return RunImageResponse(
        image=image,
        mode="generate",
        prompt='a "red" apple',
        position="1 of 2",
        elapsed=12.4,
        next_run=next_run,
        reference=reference,
    )


def test_the_page_carries_which_workspaces_the_studio_offers():
    """The tabs are drawn from this, so they are all in the row on the first paint."""
    view = StudioView(active=fake_capabilities(), backends=())
    assert studio_data(presenter().page(view))["workspaces"] == {"voice": False, "music": False}
    offered = presenter().page(view, {"voice": True, "music": True})
    assert studio_data(offered)["workspaces"] == {"voice": True, "music": True}


def test_the_page_carries_the_capabilities():
    caps = fake_capabilities(name="Fake </script> engine")
    body = presenter().page(StudioView(active=caps, backends=(("fake", "Fake", "What it is.", "mlx"),)))
    assert "<title>Fake &lt;/script&gt; engine</title>" in body
    assert "<input value=fake>" in body  # the form names the backend it was built for
    studio = studio_data(body)
    assert studio["backend"]["max_batch"] == 4 and studio["backends"] == [["fake", "Fake", "What it is.", "mlx"]]
    edit = studio["modes"][1]
    assert edit["id"] == "edit" and edit["min_references"] == 1 and edit["params"][0]["id"] == "steps"
    assert studio["rewrite_modes"] == []
    assert studio["batch_limit"] == 16


def test_a_name_cannot_end_the_data_script():
    # The JSON sits in a script tag, where "</" would close the tag and drop the rest.
    body = presenter().page(StudioView(active=fake_capabilities(name="Fake </script> engine"), backends=()))
    data = body.split("const STUDIO = ")[1].split(";</script>")[0]
    assert "</script>" not in data and "<\\/" in data
    assert studio_data(body)["backend"]["name"] == "Fake </script> engine"


def test_the_page_is_told_which_modes_a_rewriter_serves():
    # An empty list leaves the page's rewrite toggle out, so the list has to arrive.
    view = StudioView(active=fake_capabilities(), backends=(), rewrite_modes=("generate", "edit"))
    assert studio_data(presenter().page(view))["rewrite_modes"] == ["generate", "edit"]


def test_the_page_receives_video_capabilities_and_a_separate_model_list():
    view = StudioView(
        active=fake_capabilities(),
        backends=(("fake", "Fake", "Image model", "mlx"),),
        active_video=fake_video_capabilities("video-one", "Video One"),
        video_backends=(("video-one", "Video One", "Video model", "mlx"),),
    )

    data = studio_data(presenter().page(view))

    assert data["video"]["backend"] == {"id": "video-one", "name": "Video One", "badge": "24 fps"}
    assert data["video"]["backends"] == [["video-one", "Video One", "Video model", "mlx"]]
    assert data["video"]["capabilities"]["shapes"][0] == {"ratio": "16:9", "width": 960, "height": 544}


def test_an_image_becomes_an_item():
    body = presenter().run(response())
    assert 'data-seed="9"' in body and 'data-width="640"' in body and 'data-elapsed="12"' in body
    assert 'data-prompt="a &quot;red&quot; apple"' in body and 'data-position="1 of 2"' in body
    assert base64.b64encode(b"\x89PNGdata").decode() in body and "chain" not in body


def test_a_batch_adds_the_next_request():
    nxt = NextRun(
        mode="generate",
        prompt="p",
        seed=10,
        options={"steps": "8"},
        total=2,
        index=2,
        reference_token="tok",
        backend="fake",
    )
    body = presenter().run(response(nxt))
    assert chain_values(body) == {
        "steps": "8",
        "mode": "generate",
        "prompt": "p",
        "seed": "10",
        "total": "2",
        "index": "2",
        "reference_token": "tok",
        "backend": "fake",
    }
    assert 'data-progress="2 of 2"' in body
    # The image of the batch this placeholder asks for, published for the page: a batch
    # that writes each image its own instruction needs to know which image it is posting.
    assert 'data-index="2"' in body


def test_a_late_image_of_a_batch_posts_no_picture_again():
    # The references stay on the server under the token, so a large picture does
    # not travel again for each image of the batch.
    nxt = NextRun(
        mode="generate",
        prompt="p",
        seed=10,
        options={},
        total=2,
        index=2,
        reference_token="tok",
        backend="fake",
    )
    body = presenter().run(response(nxt))
    values = chain_values(body)
    assert "references" not in values and values["reference_token"] == "tok"


def test_the_rewrite_answers_with_the_data_the_page_reads():
    # This fragment is JSON, not HTML: the page puts `prompt` in the box and picks
    # `size` in the menu. So a JSON object is the contract, and the text is not escaped.
    body = HtmlPresenter.rewrite(RewriteResponse(prompt="a 貓 in the rain", size="1024x1024", elapsed=30.44))
    assert json.loads(body) == {"prompt": "a 貓 in the rain", "size": "1024x1024", "elapsed": 30.4}
    assert "貓" in body  # not escaped into \uXXXX, which the page would show as text


def test_a_rewrite_with_no_size_says_so():
    assert json.loads(HtmlPresenter.rewrite(RewriteResponse(prompt="p", size=None, elapsed=1.04)))["size"] is None


def test_a_cancelled_rewrite_answers_nothing_to_apply():
    # The page stopped it, so there are no words and no shape to put anywhere. An
    # error line would be wrong twice over: the page asked for this, and it would
    # then toast something the user already knows.
    stopped = HtmlPresenter.rewrite(RewriteResponse(prompt="a cat", size=None, elapsed=3.2, cancelled=True))
    assert json.loads(stopped) == {"cancelled": True}


def test_the_rewrite_state_is_the_data_the_button_follows():
    # The page polls this while a rewrite is in flight, so it is JSON as well. The
    # three fields are what the button draws: which phase it is in, and whether a
    # stop is on its way.
    body = HtmlPresenter.rewrite_state(RewriteProgress(running=True, stage="writing", stopping=True))
    assert json.loads(body) == {"running": True, "stage": "writing", "stopping": True}


@pytest.mark.parametrize(
    "error, text",
    [
        (InvalidJob("steps must be at least 1"), '<div class="err" data-form="1">steps must be at least 1</div>'),
        (
            BackendBusy("Wait", "studio.busy", workspace="video"),
            '<div class="err" data-code="studio.busy" data-values="{&quot;workspace&quot;: &quot;video&quot;}">Wait</div>',
        ),
        (MissingPrompt("A prompt is required."), '<div class="err">A prompt is required.</div>'),
        (
            ReferenceExpired("The reference image expired. Pick it again."),
            '<div class="err">The reference image expired. Pick it again.</div>',
        ),
        (BackendBusy("Wait"), '<div class="err">Wait</div>'),
        (Cancelled("stopped at step 3"), '<div class="hint">Cancelled (stopped at step 3).</div>'),
        (RuntimeError("out of <memory>"), '<div class="err">RuntimeError: out of &lt;memory&gt;</div>'),
    ],
)
def test_failures_become_one_line(error, text):
    assert presenter().failure(error) == text


def test_a_setting_refusal_carries_its_code_and_numbers_for_the_page():
    """The English stays for an API client; the page translates by the code."""
    error = InvalidSetting("steps must be between 1 and 100", "setting.range", setting="steps", low="1", high="100")

    assert presenter().failure(error) == (
        '<div class="err" data-form="1" data-code="setting.range"'
        ' data-values="{&quot;setting&quot;: &quot;steps&quot;, &quot;low&quot;: &quot;1&quot;, &quot;high&quot;: &quot;100&quot;}">'
        "steps must be between 1 and 100</div>"
    )


def test_progress_carries_numbers_and_the_next_poll():
    body = presenter().progress(
        RunProgress(running=True, stage="running", step=3, total=8, label="1 of 2", stopping=True, kind="image")
    )
    assert (
        'data-stage="running" data-step="3" data-total="8" data-label="1 of 2" data-kind="image" data-stopping="1"'
        in body
    )
    assert body.endswith('hx-target="#progress" hx-swap="innerHTML"></div>')
    assert presenter().progress(RunProgress()).startswith("<div hx-get")


def test_video_progress_includes_the_sampler_pass():
    body = presenter().video_progress(
        RunProgress(running=True, stage="running", step=2, total=3, kind="video", phase=2, request_id="run-a")
    )

    assert json.loads(body) == {
        "running": True,
        "stage": "running",
        "step": 2,
        "total": 3,
        "phase": 2,
        "kind": "video",
        "stopping": False,
        "request_id": "run-a",
    }


def test_the_chain_remembers_that_each_image_is_edited_on_its_own():
    """The chain re-posts what it needs, and the meaning of several references is part of it:
    without this the second image of a one-each batch would compose them instead."""
    nxt = NextRun(
        mode="edit",
        prompt="p",
        seed=10,
        options={"steps": "8"},
        total=2,
        index=2,
        reference_token="tok",
        backend="fake",
        each_reference=True,
    )
    assert chain_values(presenter().run(response(nxt)))["each_reference"] == "1"


def test_a_result_names_the_reference_it_came_from():
    """The page lines a batch result up with the picture it edited from this number, so the
    before and after wipe shows that pair. Composed, there is no single one, and it is -1."""
    item = presenter().run(response(reference=1))
    assert 'data-reference="1"' in item
    assert 'data-reference="-1"' in presenter().run(response())


def test_the_chain_carries_which_image_is_the_mask():
    """A masked batch's second request needs to know the mask from the picture, or it walks the
    mask as one more reference to edit."""
    nxt = NextRun(
        mode="edit",
        prompt="p",
        seed=10,
        options={"steps": "8"},
        total=2,
        index=2,
        reference_token="tok",
        backend="fake",
        mask=True,
    )
    assert chain_values(presenter().run(response(nxt)))["mask"] == "1"


def test_the_page_carries_the_chosen_locale_and_its_strings(tmp_path):
    (tmp_path / "en.json").write_text(json.dumps({"_label": "English", "_short": "EN"}))
    (tmp_path / "zh-TW.json").write_text(
        json.dumps({"_label": "繁體中文", "nav.workspace": "工作區"}, ensure_ascii=False)
    )
    presenter_with_locales = HtmlPresenter(
        '<html lang="en"><head><script>__LOCALE__</script></head></html>',
        LocaleCatalog(tmp_path),
    )
    view = StudioView(active=fake_capabilities(), backends=())
    english = presenter_with_locales.page(view)
    assert '<html lang="en" data-locale="en">' in english
    assert "locale-pending" not in english
    assert "window.STUDIO_STRINGS" in english
    traditional = presenter_with_locales.page(view, locale="zh-TW")
    assert '<html lang="zh-TW" data-locale="zh-TW" class="locale-pending">' in traditional
    assert "工作區" in traditional
    assert "繁體中文" in traditional
    assert not re.search(r"__LOCALE(_SHORT)?__", traditional)
    assert "STUDIO_FALLBACK" not in english
    assert "window.STUDIO_FALLBACK" in traditional


def test_the_presenter_chooses_a_locale_the_way_the_picker_persists_one(tmp_path):
    (tmp_path / "en.json").write_text(json.dumps({"ok": "yes"}))
    (tmp_path / "zh-TW.json").write_text(json.dumps({"ok": "好"}))
    chosen = HtmlPresenter('<html lang="en"></html>', LocaleCatalog(tmp_path))
    assert chosen.locale_for("zh-TW", "studio-locale=en", "en-US") == "zh-TW"
    assert chosen.locale_for(None, "studio-locale=zh-TW", "en-US") == "zh-TW"
    assert chosen.locale_for(None, None, "zh-TW") == "zh-TW"
    assert chosen.locale_for(None, None, None) == "en"
    assert HtmlPresenter('<html lang="en"></html>').locale_for("zh-TW", None, None) == "en"
