import base64
import getpass
import json
import os
import struct
import subprocess
import unittest
import urllib.error
import urllib.request
import uuid
import zlib
import binascii
from urllib.parse import quote


BASE_POSTS = "http://127.0.0.1:5000"
BASE_USERS = "http://users:5000"
created_posts = []
token = None
user_id = None


def request(method, url, auth_token=None, body=None, content_type=None):
    headers = {}
    if auth_token:
        headers["Authorization"] = "Bearer " + auth_token
    if content_type:
        headers["Content-Type"] = content_type

    req = urllib.request.Request(url, data=body, headers=headers, method=method,)
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return (response.status, response.read(), dict(response.headers),)

    except urllib.error.HTTPError as error:
        return (error.code, error.read(),dict(error.headers),)


def expect_status(result, expected):
    status = result[0]
    if status != expected:
        response_text = result[1][:300].decode("utf-8", errors="replace",)
        raise AssertionError(f"Expected HTTP {expected}, received HTTP {status}. \nResponse: {response_text}")

def json_body(result):
    return json.loads(result[1].decode("utf-8"))

def multipart(content, photo=None, filename="test.png"):
    boundary = "----PostsTest" + uuid.uuid4().hex
    parts = []
    parts.append(("--" + boundary + "\r\n").encode() + b'Content-Disposition: form-data; name="content"\r\n\r\n' + content.encode("utf-8") + b"\r\n")

    if photo is not None:
        parts.append(("--" + boundary + "\r\n").encode() + ('Content-Disposition: form-data; name="photo"; filename="' + filename + '"\r\n'
            ).encode() + b"Content-Type: image/png\r\n\r\n" + photo + b"\r\n"
        )
    parts.append(("--" + boundary + "--\r\n").encode())
    return (b"".join(parts), "multipart/form-data; boundary=" + boundary,)

def png_chunk(chunk_type, data):
    chunk = chunk_type + data
    crc = binascii.crc32(chunk) & 0xFFFFFFFF
    return (struct.pack(">I", len(data)) + chunk + struct.pack(">I", crc))

def create_valid_png():
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">2I5B", 1, 1, 8, 6, 0, 0, 0,)
    image_data = zlib.compress(b"\x00\xff\x00\x00\xff")
    return (signature + png_chunk(b"IHDR", ihdr) + png_chunk(b"IDAT", image_data) + png_chunk(b"IEND", b""))


class TestPostsAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global token, user_id
        credentials = json.loads(base64.b64decode(os.environ["TEST_CREDENTIALS_B64"]).decode("utf-8"))
        body = json.dumps(credentials).encode("utf-8")
        result = request("POST", BASE_USERS + "/login", body=body, content_type="application/json",)
        expect_status(result, 200)
        data = json_body(result)

        if not data.get("token"):
            raise AssertionError("Authentication token missing from response.")

        if not data.get("user") or not data["user"].get("id"):
            raise AssertionError("User ID missing from response.")
        token = data["token"]
        user_id = data["user"]["id"]
        print("\nAuthenticated user: " + str(user_id), flush=True,)

    def test_healthcheck(self):
        result = request("GET", BASE_POSTS + "/health",)
        expect_status(result, 200)

    def test_get_posts_without_authentication(self):
        result = request("GET", BASE_POSTS + "/posts?authors=1",)
        expect_status(result, 401)

    def test_get_posts_with_invalid_token(self):
        result = request("GET", BASE_POSTS + "/posts?authors=1", auth_token="invalid_token",)
        expect_status(result, 401)

    def test_successful_authentication(self):
        self.assertIsNotNone(token)
        self.assertIsNotNone(user_id)

    def test_create_text_post(self):
        content = "Automated Python test " + str(uuid.uuid4())
        body, content_type = multipart(content)
        result = request("POST", BASE_POSTS + "/posts", auth_token=token, body=body, content_type=content_type,)
        expect_status(result, 201)

        post = json_body(result)["post"]
        self.assertEqual(post["author_id"], user_id)
        self.assertFalse(post["has_image"])
        created_posts.append(post)

    def test_create_post_with_image(self):
        png = create_valid_png()
        body, content_type = multipart("Automated test with image", png,)
        result = request("POST", BASE_POSTS + "/posts", auth_token=token, body=body, content_type=content_type,)
        expect_status(result, 201)
        post = json_body(result)["post"]
        self.assertTrue(post["has_image"])
        self.assertEqual(post["author_id"], user_id)

        created_posts.append(post)


    def test_reject_empty_content(self):
        body, content_type = multipart("")
        result = request("POST", BASE_POSTS + "/posts", auth_token=token, body=body, content_type=content_type,)
        expect_status(result, 400)

    def test_reject_content_exceeding_5000_characters(self):
        body, content_type = multipart("A" * 5001)
        result = request("POST", BASE_POSTS + "/posts", auth_token=token, body=body, content_type=content_type,)
        expect_status(result, 400)

    def test_reject_file_that_is_not_an_image(self):
        body, content_type = multipart("Invalid image test", b"this is not an image", "fake.png",)
        result = request("POST", BASE_POSTS + "/posts", auth_token=token, body=body, content_type=content_type,)
        expect_status(result, 400)


    def test_reject_corrupted_png_with_valid_signature(self):
        corrupted_png = (b"\x89PNG\r\n\x1a\n" + b"corrupted internal content")
        body, content_type = multipart("Corrupted PNG test",corrupted_png, "corrupted.png",)
        result = request("POST", BASE_POSTS + "/posts", auth_token=token, body=body, content_type=content_type,)
        expect_status(result, 400)


    def test_retrieve_created_posts(self):
        result = request("GET", BASE_POSTS + "/posts?authors=" + str(user_id), auth_token=token,)
        expect_status(result, 200)
        data = json_body(result)
        self.assertIn("posts", data)
        returned_ids = {post["id"] for post in data["posts"]}

        for post in created_posts:
            self.assertIn(post["id"], returned_ids)

    def test_reject_request_without_authors_parameter(self):
        result = request("GET", BASE_POSTS + "/posts", auth_token=token,)
        expect_status(result, 400)

    def test_reject_invalid_authors_parameter(self):
        result = request("GET", BASE_POSTS + "/posts?authors=abc", auth_token=token,)
        expect_status(result, 400)

    def test_reject_limit_equal_to_zero(self):
        result = request("GET", BASE_POSTS + "/posts?authors=" + str(user_id) + "&limit=0", auth_token=token,)
        expect_status(result, 400)

    def test_retrieve_image_and_check_mime_type(self):
        image_posts = [post for post in created_posts if post["has_image"]]

        self.assertTrue(image_posts,"No post with an image was created.",)
        post = image_posts[0]
        result = request("GET", BASE_POSTS + "/posts/" + str(post["id"]) + "/image", auth_token=token,)

        expect_status(result, 200)
        content_type = result[2].get("Content-Type", "")
        self.assertIn("image/png", content_type)
        self.assertTrue(result[1].startswith(b"\x89PNG\r\n\x1a\n"))

    def test_retrieve_image_from_nonexistent_post(self):
        result = request("GET", BASE_POSTS + "/posts/999999999/image", auth_token=token,)
        expect_status(result, 404)

    def test_posts_are_ordered_by_date_descending(self):
        result = request("GET", BASE_POSTS + "/posts?authors=" + str(user_id) + "&limit=100", auth_token=token,)
        expect_status(result, 200)
        posts = json_body(result)["posts"]
        timestamps = [post["created_at"] for post in posts]
        self.assertEqual(timestamps, sorted(timestamps, reverse=True), "Posts are not ordered chronologically.",)

    def test_reject_invalid_authors_formats(self):
        for authors in ("abc", "1,,2", "+1", "0", "１２３"):
            with self.subTest(authors=authors):
                result = request("GET", BASE_POSTS + "/posts?authors=" + quote(authors, safe=","), auth_token=token,)
                expect_status(result, 400)

    def test_reject_invalid_limits(self):
        for limit in ("0", "101", "+1", "abc", "1.5", "999999"):
            with self.subTest(limit=limit):
                result = request("GET", BASE_POSTS + "/posts?authors=" + str(user_id) + "&limit=" + limit, auth_token=token,)
                expect_status(result, 400)

    def test_accept_limit_with_leading_zeros(self):
        result = request("GET", BASE_POSTS + "/posts?authors=" + str(user_id) + "&limit=001", auth_token=token,)
        expect_status(result, 200)

    def test_reject_create_post_without_multipart(self):
        result = request("POST", BASE_POSTS + "/posts", auth_token=token, body=b'{"content":"test"}', content_type="application/json",)
        expect_status(result, 400)



def run_from_host():
    print("\nChecking containers...")
    containers = subprocess.run(["docker", "compose", "ps"], text=True,)

    if containers.returncode != 0:
        raise SystemExit("Unable to check Docker containers.")

    print("\nAUTHENTICATION")
    username = input("Username: ")
    password = getpass.getpass("Password: ")
    credentials = json.dumps({"username": username,"password": password,})
    credentials_b64 = base64.b64encode(credentials.encode("utf-8")).decode("ascii")


    with open(__file__, "r", encoding="utf-8") as file:
        test_source = file.read()

    print("\nRunning tests inside the Posts container...\n")
    command = ["docker", "compose", "exec", "-T", "-e", "RUNNING_IN_POSTS_CONTAINER=1", "-e", "TEST_CREDENTIALS_B64=" + credentials_b64, "posts", "python", "-",]
    result = subprocess.run(command, input=test_source.encode("utf-8"), capture_output=True,)
    print(result.stdout.decode("utf-8", errors="replace"))
    print(result.stderr.decode("utf-8", errors="replace"))

    if result.returncode != 0:
        raise SystemExit(1)
    print("\nTests completed")



if __name__ == "__main__":
    if os.environ.get("RUNNING_IN_POSTS_CONTAINER") == "1":
        unittest.main(verbosity=2)
    else:
        run_from_host()

