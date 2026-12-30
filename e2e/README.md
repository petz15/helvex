# Test copy

For every PR, `.github/workflows/test-copy.yml` starts a temporary copy of the app on a GitHub machine: Postgres with all migrations, 60 made-up companies ([seed.py](seed.py)), the API and the website. It runs all backend tests on that Postgres, opens the main pages in a browser, and posts before/after pictures of every screen that looks different.

The repo is public, and so are logs and pictures. **Never put real data or secrets in the copy.**

## Add a check

Every change users can see gets one in [test_pages.py](test_pages.py):

```python
def test_filter_by_own_status(owner):
    page = owner.open("/de/app/companies")
    page.get_by_label("Status").select_option("interesting")
    page.get_by_text("Alpina Informatik").first.wait_for()
    owner.shot("Companies filtered by status")
```

- Users: `visitor` (not logged in), `owner` (organisation with the top plan), `other_org` (another organisation, free plan), `admin`.
- A test fails by itself when a page crashes, logs an error or gets an error from the API.
- `shot(name)` takes the picture for the PR. The product manager reads the name: letters, digits, spaces and hyphens only.
- Data a test needs goes into `seed.py`. Keep it made up and the same on every run.
- Anything private to an organisation also gets a check that `other_org` cannot see it.

The browser part only runs on GitHub. `test-copy-before` builds the version without the PR, only for the pictures; its problems never count.
