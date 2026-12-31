import random

from locust import FastHttpUser, task

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
NUM_URLS = 1000


def encode(n: int) -> str:
    chars = []
    while n:
        n, r = divmod(n, 62)
        chars.append(ALPHABET[r])
    return "".join(reversed(chars))


CODES = [encode(i) for i in range(1, NUM_URLS + 1)]


class Redirector(FastHttpUser):
    @task
    def follow_short_link(self):
        code = random.choice(CODES)
        # allow_redirects=False: we measure OUR server, not the destination site
        self.client.get(f"/{code}", allow_redirects=False, name="/{code}")