"""Publish due, approved posts from queue.json with Instagram's official API.

Standard library only. The key is read from IG_TOKEN and is never printed.
"""
import datetime as dt, json, os, sys, time, urllib.error, urllib.parse, urllib.request

API = os.environ.get("IG_API", "https://graph.instagram.com/v26.0")
LATE_HOURS = 6   # older than this is marked missed, so a backlog never floods the page
POLL = float(os.environ.get("POLL_SECONDS", "5"))


def call(method, path, **params):
    params["access_token"] = os.environ["IG_TOKEN"]
    data = urllib.parse.urlencode(params)
    url = f"{API}/{path}"
    req = (urllib.request.Request(f"{url}?{data}") if method == "GET"
           else urllib.request.Request(url, data=data.encode(), method="POST"))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", {}).get("message", "")
        except ValueError:
            msg = ""
        raise RuntimeError(f"Instagram said {e.code}: {msg}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Could not reach Instagram: {e.reason}") from None


def publish(user_id, item):
    image = "https://raw.githubusercontent.com/{}/{}/{}".format(
        os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"],
        urllib.parse.quote(item["image"]))
    box = call("POST", f"{user_id}/media", image_url=image, caption=item["caption"])["id"]
    for _ in range(24):
        status = call("GET", box, fields="status_code").get("status_code")
        if status == "FINISHED":
            return call("POST", f"{user_id}/media_publish", creation_id=box)["id"]
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process the image ({status})")
        time.sleep(POLL)
    raise RuntimeError("Instagram took too long to process the image")


def main():
    if not os.environ.get("IG_TOKEN"):
        sys.exit("The IG_TOKEN secret is missing. Add it in the repo settings.")
    now = dt.datetime.now(dt.timezone.utc)
    check = os.environ.get("CHECK_ONLY") == "true"
    queue = json.load(open("queue.json", encoding="utf-8"))
    log = json.load(open("posted.json", encoding="utf-8"))
    due = sorted((i for i in queue if i.get("approved") is True and i["id"] not in log
                  and dt.datetime.fromisoformat(i["publish_at"]) <= now),
                 key=lambda i: dt.datetime.fromisoformat(i["publish_at"]))
    if not due and not check:
        return print("Nothing due.")

    me = call("GET", "me", fields="user_id,username")
    want = os.environ.get("IG_USERNAME", "").lstrip("@").lower()
    if want != me["username"].lower():
        sys.exit(f"The key is for @{me['username']}, but IG_USERNAME is '{want}'. Nothing posted.")
    print(f"Connected to @{me['username']}.")
    if check:
        return print(f"Check only: {len(due)} due, nothing posted.")

    # If an earlier run posted but could not save its log, don't post again.
    recent = {(m.get("caption") or "").strip(): m["id"] for m in
              call("GET", f"{me['user_id']}/media", fields="id,caption", limit=25).get("data", [])}
    failed = False
    for item in due:
        late = now - dt.datetime.fromisoformat(item["publish_at"])
        try:
            if item["caption"].strip() in recent:
                entry = {"status": "posted", "media_id": recent[item["caption"].strip()]}
            elif late > dt.timedelta(hours=LATE_HOURS):
                entry = {"status": "missed"}
            else:
                entry = {"status": "posted", "media_id": publish(me["user_id"], item)}
        except (RuntimeError, KeyError) as e:
            print(f"{item['id']}: FAILED, will retry. {e}")
            failed = True
            continue
        entry["at"] = now.isoformat(timespec="seconds")
        log[item["id"]] = entry
        with open("posted.json", "w", encoding="utf-8") as f:
            json.dump(log, f, ensure_ascii=False, indent=2)
        print(f"{item['id']}: {entry['status']}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
