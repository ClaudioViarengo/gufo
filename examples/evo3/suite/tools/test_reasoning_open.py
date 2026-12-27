"""Opt-in local Qwen4 regression for RC16 empty reasoning and first-token preview."""
import argparse
import http.client
import json


def verify(port, model, effort, stream):
    schema = {"type": "object", "additionalProperties": False,
              "properties": {"answer": {"type": "string", "enum": ["A", "B"]}},
              "required": ["answer"]}
    body = dict(model=model, messages=[dict(role="user",content=(
        "Select the option matching the identifier 71826. (A) 71826 (B) 71862. "
        'Only return JSON with the field "answer".'))],
        temperature=0.1, seed=42, reasoning_effort=effort,
        reasoning_budget_tokens=256, max_tokens=384, cache_prompt=False,
        chat_template_kwargs={"enable_thinking": True}, stream=stream,
        response_format={"type":"json_schema","json_schema":{
            "name":"choice","strict":True,"schema":schema}})
    if stream:
        body["stream_options"] = {"include_usage": True}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=90)
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(body).encode(),
                     {"Content-Type": "application/json"})
        res = conn.getresponse()
        assert res.status == 200, res.status
        text = ""
        usage = {}
        ended = False
        if stream:
            for line in res:
                if not line.startswith(b"data:"):
                    continue
                part = line[5:].strip()
                if part == b"[DONE]":
                    ended = True
                    break
                data = json.loads(part)
                assert not data.get("error")
                usage = data.get("usage") or usage
                for item in data.get("choices", []):
                    text += item.get("delta", {}).get("content") or ""
            assert ended
        else:
            data = json.load(res)
            text = data["choices"][0]["message"]["content"]
            usage = data["usage"]
        n = usage["completion_tokens_details"]["reasoning_tokens"]
        assert 0 < n <= 256, n
        assert json.loads(text) == {"answer": "A"}
        print(effort, "stream" if stream else "json", n, "reasoning tokens, valid answer")
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    for level in ("medium", "high", "xhigh"):
        for streaming in (False, True):
            verify(args.port, args.model, level, streaming)
