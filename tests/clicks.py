"""A test client that clicks like the front end: whatever starts a run, or turns
a schedule on, sends the price it shows. A test that gives `price_usd` itself is
left alone."""
import re

from fastapi.testclient import TestClient


class Clicks(TestClient):
    def shown(self, path):
        """The price on the button behind this path, or None when it has none."""
        def read(url):
            answer = self.get(url)
            return answer.json() if answer.status_code == 200 else {}
        loop = re.fullmatch(r"/api/loops/(\d+)(/run)?", path)
        if loop:
            return read(f"/api/loops/{loop[1]}").get("full_run_estimate_usd", 0)
        run = re.fullmatch(r"/api/runs/(.+)/regroup", path)
        if run:
            return ((read(f"/api/runs/{run[1]}").get("result") or {}).get("regroup") or {"estimate_usd": .55})["estimate_usd"]
        chat, action = re.fullmatch(r"/api/chats/(\d+)/actions/(.+)", path).groups()
        for turn in read(f"/api/chats/{chat}").get("turns", []):
            for item in turn.get("cards", []) + turn.get("choices", []):
                if action in (item.get("card_id"), item.get("action_id")):
                    return item.get("estimate_usd") or item.get("schedule_estimate_usd") or item.get("price_usd")
        return None

    def _priced(self, url, json):
        price = None if "price_usd" in (json or {}) else self.shown(url)
        return json if price is None else {**(json or {}), "price_usd": price}

    def post(self, url, json=None, **options):
        if re.search(r"/run$|/regroup$|/actions/", url):
            json = self._priced(url, json)
        return super().post(url, json=json, **options)

    def patch(self, url, json=None, **options):
        if (json or {}).get("schedule_enabled"):
            json = self._priced(url, json)
        return super().patch(url, json=json, **options)
