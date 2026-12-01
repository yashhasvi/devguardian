
import os
import requests

from pathlib import Path
from dotenv import load_dotenv


# Load environment variables from backend/.env
BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


# Get our GitHub token
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
# GitHub API configuration
GITHUB_API_URL = "https://api.github.com"

HEADERS = {
    "Accept": "application/vnd.github+json",
    "Authorization": f"Bearer {GITHUB_TOKEN}",
    "X-GitHub-Api-Version": "2026-03-10"
}


def get_repository(owner, repo):
    """
    Retrieve information about a GitHub repository.
    """

    if not GITHUB_TOKEN:
        raise RuntimeError("GITHUB_TOKEN is missing from .env")

    url = f"{GITHUB_API_URL}/repos/{owner}/{repo}"

    response = requests.get(
        url,
        headers=HEADERS,
        timeout=15
    )

    response.raise_for_status()

    data = response.json()

    return {
        "name": data["name"],
        "full_name": data["full_name"],
        "description": data["description"],
        "private": data["private"],
        "default_branch": data["default_branch"],
        "html_url": data["html_url"]
    }


def get_latest_commits(owner, repo):
    """
    Retrieve the latest five commits from a repository.
    """

    if not GITHUB_TOKEN:
        raise RuntimeError("GITHUB_TOKEN is missing from .env")

    url = f"{GITHUB_API_URL}/repos/{owner}/{repo}/commits"

    response = requests.get(
        url,
        headers=HEADERS,
        params={"per_page": 5},
        timeout=15
    )

    response.raise_for_status()

    commits = response.json()

    result = []

    for commit in commits:

        result.append({
            "sha": commit["sha"],
            "message": commit["commit"]["message"],
            "author": commit["commit"]["author"]["name"],
            "date": commit["commit"]["author"]["date"]
        })

    return result


if __name__ == "__main__":

    print("Connecting to GitHub...")

    try:

        repository = get_repository(
            "yashhasvi",
            "devguardian"
        )

        print("\nRepository information:")
        print(repository)

        commits = get_latest_commits(
            "yashhasvi",
            "devguardian"
        )

        print("\nLatest commits:")

        for commit in commits:
            print(commit)

        print("\nGitHub integration successful!")

    except requests.exceptions.HTTPError as error:
        print("GitHub API returned an HTTP error:", error)

    except requests.exceptions.RequestException as error:
        print("Network error:", error)

    except (RuntimeError, KeyError) as error:
        print("Configuration or response error:", error)

