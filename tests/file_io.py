"""Bounded retries for transient Windows locks on test-owned artifacts."""
import time

def retry(operation):
    for attempt in range(41):
        try: return operation()
        except PermissionError:
            if attempt==40: raise
            time.sleep(.05)

def fresh(path):
    retry(lambda:path.unlink(missing_ok=True))
    return path

def write_bytes(path,data):return retry(lambda:path.write_bytes(data))
def write_text(path,text):return retry(lambda:path.write_text(text,encoding='utf-8'))
