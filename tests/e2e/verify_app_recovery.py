"""Recovery checks for the library and film editor. Run against a fresh studio --stub.

Usage: uv run --with playwright python tests/e2e/verify_app_recovery.py <port>
All files live in disposable browser contexts. The private operation is a synthetic response.
"""

import sys

from playwright.sync_api import expect, sync_playwright


def check_move(page, url):
    page.goto(url + "/store.js")
    page.evaluate("""async () => {
      window.store = await import('/store.js');
      await store.forget(true);
      await store.put('items', {id: 'one', blob: new Blob(['one'])});
      await store.put('items', {id: 'two', blob: new Blob(['two'])});
      await store.put('jobs', {id: 'job', state: 'failed'});
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function (row) {
        if (row.id === 'two') throw new DOMException('Full', 'QuotaExceededError');
        return put.call(this, row);
      };
      try { await store.forget(false); } catch { window.failed = true; }
      finally { IDBObjectStore.prototype.put = put; }
      window.snapshot = async () => [store.forgetting(), localStorage.forget, document.documentElement.dataset.keep,
        (await store.all('items')).length, (await store.all('jobs')).length];
      window.disk = async () => {
        const db = await new Promise(resolve => { const r = indexedDB.open('open-imagine-library'); r.onsuccess = () => resolve(r.result); });
        const counts = await Promise.all(['items', 'jobs'].map(name => new Promise(resolve => {
          const r = db.transaction(name).objectStore(name).count(); r.onsuccess = () => resolve(r.result);
        })));
        db.close();
        return counts;
      };
    }""")
    assert page.evaluate("window.failed && snapshot()") == [True, "yes", "no", 2, 1]
    assert page.evaluate("disk()") == [0, 0]
    # Even a request that succeeded may be rolled back at commit.
    assert page.evaluate("""async () => {
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function (row) {
        const request = put.call(this, row);
        if (this.name === 'jobs') request.onsuccess = () => this.transaction.abort();
        return request;
      };
      try { await store.forget(false); } catch { return snapshot(); }
      finally { IDBObjectStore.prototype.put = put; }
    }""") == [True, "yes", "no", 2, 1]
    assert page.evaluate("disk()") == [0, 0]
    page.evaluate("""async () => {
      await Promise.all([store.forget(false), store.put('items', {id: 'three'})]);
      const clear = IDBObjectStore.prototype.clear;
      IDBObjectStore.prototype.clear = function () {
        const r = clear.call(this);
        if (this.name === 'jobs') this.transaction.abort();
        return r;
      };
      window.failed = false;
      try { await store.forget(true); } catch { window.failed = true; }
      finally { IDBObjectStore.prototype.clear = clear; }
    }""")
    assert page.evaluate("window.failed && snapshot()") == [False, None, None, 3, 1]
    assert page.evaluate("disk()") == [3, 1]
    assert page.evaluate("async () => { await store.forget(true); return snapshot(); }") == [True, "yes", "no", 3, 1]
    assert page.evaluate("disk()") == [0, 0]


def request(page, url, failure):
    page.goto(url + "/")
    expect(page.locator("#model")).to_contain_text("Qwen")
    page.evaluate(
        """async failure => {
      window.store = await import('/store.js');
      window.library = (await import('/local.js')).local;
      const canvas = document.createElement('canvas'), original = window.fetch;
      const image = canvas.toDataURL().split(',')[1];
      const editing = failure === 'blob' || failure === 'done';
      if (editing) {
        const source = await new Promise(resolve => canvas.toBlob(resolve));
        await library.restore({id: 'source', name: 'source.png', kind: 'picture'}, source);
      }
      window.calls = [];
      window.fetch = async (path, options) => {
        if (!String(path).startsWith('/api/v1/operations')) return original(path, options);
        calls.push([options.method, path]);
        if (options.method === 'DELETE') {
          window.atDelete = [(await store.all('items')).length, (await store.all('jobs'))[0]?.state];
          return new Response(null, {status: 204});
        }
        if (path.endsWith('/cancel')) return new Response(null, {status: 204});
        if (path.endsWith('/operations')) return Response.json({id: 'fixture'});
        if (path.endsWith('/result')) {
          if (failure === 'delay') await new Promise(resolve => { window.resume = resolve; });
          return Response.json({images: [image]});
        }
        return Response.json({status: 'succeeded'});
      };
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function (row) {
        if ((failure === 'item' && this.name === 'items') || (failure === 'done' && row.state === 'done') ||
            (failure === 'blob' && row.steps?.main?.blob)) throw new DOMException('Full', 'QuotaExceededError');
        return put.call(this, row);
      };
      await library.ask({kind: 'picture', action: 'picture', mode: editing ? 'edit' : 'generate',
        model: 'fixture', text: 'test picture', media: editing ? [{id: 'source'}] : []});
    }""",
        failure,
    )


def check_retry(page, url, failure="item"):
    request(page, url, failure)
    expect(page.locator("#wall .tile.failed")).to_have_count(1, timeout=15000)
    assert page.evaluate("calls.map(one => one[0])") == ["POST", "GET", "GET"]
    if failure in {"blob", "done"}:
        # Free space by removing the input. Reload purges it, leaving just the job checkpoint.
        assert page.evaluate("async () => (await store.all('items')).map(row => row.id)") == ["source"]
        page.evaluate("library.remove('source', true)")
    else:
        assert page.evaluate("async () => (await store.all('items')).length") == 0
    assert page.evaluate("async () => (await store.all('jobs'))[0].steps.main.operation") == "fixture"
    assert page.evaluate("async () => !!(await store.all('jobs'))[0].steps.main.blob") == (failure != "blob")
    page.reload()
    expect(page.locator("#wall .tile.failed")).to_have_count(1)
    assert page.evaluate("async () => (await (await import('/store.js')).all('items')).length") == 0
    page.evaluate("""async () => {
      window.store = await import('/store.js');
      window.calls = [];
      const original = window.fetch;
      window.fetch = async (path, options) => {
        if (!String(path).startsWith('/api/v1/operations')) return original(path, options);
        calls.push(options.method);
        if (options.method === 'DELETE') {
          window.atDelete = [(await store.all('items')).length, (await store.all('jobs'))[0]?.state];
          return new Response(null, {status: 204});
        }
        if (path.endsWith('/result')) return Response.json({images: [document.createElement('canvas').toDataURL().split(',')[1]]});
        return Response.json({status: 'succeeded'});
      };
    }""")
    page.get_by_role("button", name="Try saving again").click()
    page.wait_for_function("window.atDelete")
    assert page.evaluate("atDelete") == [1, "done"]
    # A Stop button drawn just before the commit must not consume the completion notice.
    assert (
        page.evaluate("""async () => {
      const {local} = await import('/local.js');
      const [job] = await local.jobs();
      await local.stop(job.id);
      return (await local.jobs())[0]?.state;
    }""")
        == "done"
    )

    assert page.evaluate("calls") == (["GET", "GET", "DELETE"] if failure == "blob" else ["DELETE"])
    expect(page.locator("#wall .tile[data-id]:not(.waiting)")).to_have_count(1)


def check_erase(page, url):
    request(page, url, "delay")
    page.wait_for_function("window.resume !== undefined")
    page.evaluate("""async () => {
      await library.ask({kind: 'picture', text: 'queued', media: [{id: 'old input'}]});
      await library.ask({kind: 'picture', text: 'also queued'});
    }""")
    assert page.evaluate("async () => (await store.all('jobs')).length") == 3
    page.click("#prefs-open")
    page.click("#prefs-browser")
    expect(page.locator("#kept-clear")).to_be_enabled()
    page.click("#kept-clear")
    page.click("#kept-yes")
    expect(page.locator("#toast")).to_contain_text("Everything is erased")
    assert page.evaluate("async () => (await store.all('jobs')).length") == 0
    assert page.evaluate("calls.some(([, path]) => path.endsWith('/cancel'))")
    page.evaluate("resume()")
    # A later job proves the worker has passed the delayed completion and is still running.
    page.evaluate(
        "library.ask({kind: 'picture', action: 'picture', mode: 'generate', model: 'fixture', text: 'new', media: [{id: 'absent'}]})"
    )
    expect(page.locator("#wall .tile.failed")).to_have_count(1, timeout=15000)
    assert page.evaluate("async () => (await library.jobs()).map(job => job.wish.text)") == ["new"]
    assert page.evaluate("async () => (await store.all('items')).length") == 0
    assert page.evaluate("calls.filter(([, path]) => path.endsWith('/operations')).length") == 1
    page.reload()
    assert page.evaluate("async () => (await (await import('/local.js')).local.jobs()).map(job => job.wish.text)") == [
        "new"
    ]


def film(page, url):
    page.goto(url + "/film/")
    page.wait_for_function("!!window.editorCreate")
    page.evaluate("""async () => {
      const root = await navigator.storage.getDirectory();
      window.handle = await root.getDirectoryHandle('test-film', {create: true});
      window.facts = {title: 'Test', size: [640, 360, '16:9']};
      window.cut = '07-edit/edit.json';
      window.folder = new (await import('/film/folder.js')).Folder(handle);
    }""")


def check_create(page, url):
    film(page, url)
    assert page.evaluate("""async () => {
      await folder.write(cut, 'existing work');
      try { await editorCreate(handle, facts); } catch { return [await folder.text(cut), await folder.text('project.json')]; }
    }""") == ["existing work", None]
    assert page.evaluate("""async () => {
      await folder.write('project.json', 'existing manifest');
      try { await editorCreate(handle, facts); } catch { return [await folder.text(cut), await folder.text('project.json')]; }
    }""") == ["existing work", "existing manifest"]


def open_film(page, url):
    film(page, url)
    page.evaluate("""async () => {
      await editorCreate(handle, facts);
      await editorOpen(handle);
      window.project = editorApp.project;
      window.edit = note => { project.edit.note = note; project.touch(); };
      window.write = project.folder.write.bind(project.folder);
    }""")


def check_save(page, url):
    open_film(page, url)
    assert page.evaluate("""async () => {
      project.folder.write = (path, data) => { if (path === cut) throw new Error('Full'); return write(path, data); };
      edit('first');
      try { await project.save(); } catch { return project.dirty; }
    }""")
    expect(page.locator("#state")).to_have_text("Not saved")
    assert page.evaluate("!dispatchEvent(new Event('beforeunload', {cancelable: true}))")
    blocked_back(page)
    page.evaluate("() => { project.folder.write = write; }")
    page.click("#retry-save")
    expect(page.locator("#state")).to_have_text("Saved")
    assert page.evaluate("async () => JSON.parse(await folder.text(cut)).note") == "first"
    assert page.evaluate("""async () => {
      edit('second');
      project.folder.write = async (path, data) => {
        if (path === cut) {
          if (!project.dirty) throw new Error('Unload protection lost');
          edit('third');
        }
        await write(path, data);
      };
      const saved = await project.save();
      project.folder.write = write;
      return [saved, project.dirty, JSON.parse(await folder.text(cut)).note];
    }""") == [False, True, "second"]
    assert (
        page.evaluate("async () => { await project.save(); return JSON.parse(await folder.text(cut)).note; }")
        == "third"
    )


def blocked_back(page, *, home=False):
    page.evaluate("window.popped = false; addEventListener('popstate', () => { window.popped = true; }, {once: true})")
    if home:
        page.click("#home")
    else:
        page.evaluate("history.back()")
    page.wait_for_function("window.popped && (history.state?.film || !editorApp.project)")
    assert page.evaluate("[editorApp.project === project, sessionStorage.film, project.dirty]") == [
        True,
        "test-film",
        True,
    ]


def check_leave(page, url):
    open_film(page, url)
    page.evaluate("""async () => {
      edit('mine');
      await folder.write(cut, JSON.stringify({shots: [], note: 'theirs'}));
      await project.save();
    }""")
    expect(page.locator("#conflict")).to_be_visible()
    blocked_back(page, home=True)
    blocked_back(page)
    page.click("#mine")
    expect(page.locator("#conflict")).to_be_hidden()
    assert page.evaluate("async () => JSON.parse(await folder.text(cut)).note") == "mine"
    page.evaluate("""async () => {
      edit('new edit');
      await folder.write(cut, JSON.stringify({shots: [], note: 'external'}));
      await project.save();
    }""")
    page.click("#theirs")
    expect(page.locator("#conflict")).to_be_hidden()
    assert page.evaluate("[project.edit.note, project.dirty]") == ["external", False]
    page.click("#home")
    expect(page.locator("#start")).to_be_visible()
    assert page.evaluate("sessionStorage.film") is None


def main():
    url = f"http://127.0.0.1:{sys.argv[1]}"
    with sync_playwright() as tool:
        browser = tool.chromium.launch()
        cases = [check_move, check_retry, check_erase, check_create, check_save, check_leave]
        for check in cases:
            for failure in ["item", "done", "blob"] if check is check_retry else [None]:
                context = browser.new_context(locale="en-US")
                page = context.new_page()
                problems = []
                page.on("pageerror", problems.append)
                page.set_default_timeout(20000)
                if failure:
                    check(page, url, failure)
                else:
                    check(page, url)
                assert not problems, problems
                context.close()
                print("PASS", check.__name__, failure or "", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
