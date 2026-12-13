"""
webapp/klien_node.py - Pembungkus HTTP API ke node blockchain (stdlib urllib).

Kompatibel Python >= 3.8.
"""
import json
import urllib.error
import urllib.parse
import urllib.request


class KlienNode:
    def __init__(self, base_url, timeout=15):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method, path, data=None, params=None):
        url = self.base_url + path
        if params:
            qs = urllib.parse.urlencode(params)
            url = "{}?{}".format(url, qs)
        body = None if data is None else json.dumps(data).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, method=method, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8"))
            except Exception:
                return e.code, {"pesan": "HTTP error {}".format(e.code)}
        except Exception as e:
            return None, {"error": str(e), "pesan": "node tidak terjangkau: {}".format(e)}

    def status(self):
        return self._request("GET", "/status")

    def chain(self, dari=0):
        params = {"dari": dari} if dari else None
        return self._request("GET", "/chain", params=params)

    def block(self, idx):
        return self._request("GET", "/blocks/{}".format(idx))

    def cek_pow(self, idx):
        return self._request("GET", "/blocks/{}/pow".format(idx))

    def ledger(self):
        return self._request("GET", "/ledger")

    def connections(self):
        return self._request("GET", "/connections")

    def pool(self):
        return self._request("GET", "/pool")

    def nonce(self, alamat):
        return self._request("GET", "/nonce/{}".format(urllib.parse.quote(alamat, safe="")))

    def rejections(self):
        return self._request("GET", "/rejections")

    def validate(self):
        return self._request("GET", "/validate")

    def contracts(self):
        return self._request("GET", "/contracts")

    def contract_state(self, alamat):
        return self._request("GET", "/contracts/{}/state".format(alamat))

    def baca_contract(self, alamat, fungsi, args=None):
        params = {"fungsi": fungsi}
        if args:
            for k, v in args.items():
                if isinstance(v, bool):
                    params[k] = "true" if v else "false"
                else:
                    params[k] = str(v)
        return self._request("GET", "/contracts/{}/baca".format(alamat), params=params)

    def kirim_transaksi(self, tx):
        return self._request("POST", "/transactions/new", {"transaction": tx})

    def mine(self, siarkan=True):
        return self._request("POST", "/mine", {"siarkan": siarkan})

    def resolve(self):
        return self._request("POST", "/resolve", {})

    def tamper(self, idx):
        return self._request("POST", "/debug/tamper", {"index": idx})
