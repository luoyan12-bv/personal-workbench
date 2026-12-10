# -*- coding: utf-8 -*-
"""飞书发送：优先用自建应用（可发图片+文件），退化为群自定义机器人 webhook（仅文本）"""
import json
import os
import uuid
import urllib.request

HOST = "https://open.feishu.cn/open-apis"


def _post_json(url, payload, token=None):
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_file(url, path, field, extra, token):
    boundary = "----b" + uuid.uuid4().hex
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    parts = []
    for k, v in extra.items():
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, k, v)).encode("utf-8"))
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                  "Content-Type: application/octet-stream\r\n\r\n" % (boundary, field, name)).encode("utf-8"))
    parts.append(data)
    parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "multipart/form-data; boundary=" + boundary)
    req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


class Feishu(object):
    def __init__(self, cfg):
        self.cfg = cfg
        self.app_id = cfg.get("feishu_app_id")
        self.app_secret = cfg.get("feishu_app_secret")
        self.chat_id = cfg.get("chat_id")
        self.webhook = cfg.get("feishu_webhook")
        self._tok = None

    def token(self):
        if self._tok:
            return self._tok
        j = _post_json(HOST + "/auth/v3/tenant_access_token/internal",
                       {"app_id": self.app_id, "app_secret": self.app_secret})
        if j.get("code") != 0:
            raise RuntimeError("tenant_access_token: %s %s" % (j.get("code"), j.get("msg")))
        self._tok = j["tenant_access_token"]
        return self._tok

    @property
    def use_app(self):
        return bool(self.app_id and self.app_secret and self.chat_id)

    def send_text(self, text):
        if self.use_app:
            j = _post_json(HOST + "/im/v1/messages?receive_id_type=chat_id",
                           {"receive_id": self.chat_id, "msg_type": "text",
                            "content": json.dumps({"text": text}, ensure_ascii=False)},
                           self.token())
            if j.get("code") != 0:
                raise RuntimeError("send_text: %s %s" % (j.get("code"), j.get("msg")))
            return j["data"]["message_id"]
        if not self.webhook:
            raise RuntimeError("no feishu credential configured")
        j = _post_json(self.webhook, {"msg_type": "text", "content": {"text": text}})
        if j.get("code") not in (0, None) and j.get("StatusCode") not in (0, None):
            raise RuntimeError("webhook: %s" % json.dumps(j, ensure_ascii=False))
        return "webhook-ok"

    def send_image(self, path):
        if not self.use_app:
            raise RuntimeError("发图需要自建应用凭据（feishu_app_id/feishu_app_secret）")
        up = _post_file(HOST + "/im/v1/images", path, "image", {"image_type": "message"}, self.token())
        if up.get("code") != 0:
            raise RuntimeError("upload image: %s %s" % (up.get("code"), up.get("msg")))
        key = up["data"]["image_key"]
        j = _post_json(HOST + "/im/v1/messages?receive_id_type=chat_id",
                       {"receive_id": self.chat_id, "msg_type": "image",
                        "content": json.dumps({"image_key": key})}, self.token())
        if j.get("code") != 0:
            raise RuntimeError("send_image: %s %s" % (j.get("code"), j.get("msg")))
        return j["data"]["message_id"]

    def send_file(self, path):
        if not self.use_app:
            raise RuntimeError("发文件需要自建应用凭据（feishu_app_id/feishu_app_secret）")
        name = os.path.basename(path)
        up = _post_file(HOST + "/im/v1/files", path, "file",
                        {"file_type": "stream", "file_name": name}, self.token())
        if up.get("code") != 0:
            raise RuntimeError("upload file: %s %s" % (up.get("code"), up.get("msg")))
        key = up["data"]["file_key"]
        j = _post_json(HOST + "/im/v1/messages?receive_id_type=chat_id",
                       {"receive_id": self.chat_id, "msg_type": "file",
                        "content": json.dumps({"file_key": key})}, self.token())
        if j.get("code") != 0:
            raise RuntimeError("send_file: %s %s" % (j.get("code"), j.get("msg")))
        return j["data"]["message_id"]