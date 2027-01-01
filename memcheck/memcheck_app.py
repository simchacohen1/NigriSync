"""TEST ONLY, never deployed or merged: the real service with one extra route that runs the real subject read against a made-up Nigri.
Started by .github/workflows/subjects-memory.yml inside a 512 MiB limit, to see how much memory one read needs."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
os.environ.setdefault('SYNC_API_KEY', 'made-up-key')
import app as server
import nigri_course_reader as R
import nigri_mark_subjects as M
app = server.app
LOGIN = '<form method="post" action="?section=teachers&login=1"><input name="login"><input name="password" type="password"><input type="submit" name="submit" value="Go"></form>'
GRADES = ''.join('<option value="%d">Class %d</option>' % (1000 + n, n) for n in range(60)) + '<option value="30">B7 ET 1</option>'
def blank(rows):   # `rows` makes the page heavier, as the real page's size is not known
    return ('<select id="testGradeID" onchange="fetch(\'?list=topics\').then(r=>r.text()).then(t=>{document.getElementById(\'box\').innerHTML=t})"><option value="">Choose</option>' + GRADES + '</select>'
            '<span id="box"><select id="testTopicID"><option value="142">Old</option></select></span><table>' + ''.join('<tr><td>Row %d</td><td><input name="a%d"></td><td><select><option>1<option>2<option>3</select></td></tr>' % (n, n) for n in range(rows)) + '</table>')
TOPICS = '<select id="testTopicID">' + ''.join('<option value="%d">Subject %d</option>' % (800 + n, n) for n in range(17)) + '</select>'

def launcher(rows):
    real = R.playwright_launcher(None)   # the very browser start the service uses
    def launch():
        page, close = real()
        def answer(route):
            q = route.request
            html = 'Welcome' if q.method == 'POST' else blank(rows) if 'spec=tests' in q.url else TOPICS if 'list=topics' in q.url else LOGIN
            route.fulfill(status=200, content_type='text/html', body=html)
        class Route:
            def __init__(self, r): self.r, self.request = r, r.request
            def continue_(self): answer(self.r)
            def abort(self): self.r.abort()
        class Page:
            def __getattr__(self, n): return getattr(page, n)
            def route(self, pattern, handler): page.route(pattern, lambda r: handler(Route(r)))
        return Page(), close
    return launch

@app.get('/memcheck/<int:rows>')
def memcheck(rows):
    return json.dumps({'subjects': len(M.read_subjects('u', 'made-up', 'B7 ET 1', launcher(rows), tries=20, ms=250))})
