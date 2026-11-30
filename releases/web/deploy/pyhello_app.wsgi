"""Smoke test for Python-under-Apache (mod_wsgi, daemon mode): a CherryPy app at http://localhost/pyhello/."""
import sys
import cherrypy


class Root:
    @cherrypy.expose
    def index(self):
        return (f"<!doctype html><title>pyhello</title><p>CherryPy {cherrypy.__version__} under Apache mod_wsgi, "
                f"Python {sys.version.split()[0]}, interpreter {sys.prefix}</p>")

    @cherrypy.expose
    @cherrypy.tools.json_out()
    def api(self, n="3"):
        return {"n": int(n), "squares": [i * i for i in range(int(n))]}


cherrypy.config.update({"environment": "embedded", "engine.autoreload.on": False, "log.screen": False})
application = cherrypy.Application(Root(), script_name=None)
