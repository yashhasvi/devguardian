
import os
import sys
import requests
from dotenv import load_dotenv

load_dotenv()

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
DEFAULT_REPO = os.getenv("GITHUB_REPO")
BASE_URL = "https://api.github.com"


def get_headers():
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }


def get_repository_info(repo):
    response = requests.get(
        f"{BASE_URL}/repos/{repo}",
        headers=get_headers(),
        timeout=15
    )
    response.raise_for_status()
    return response.json()


def get_latest_commits(repo, limit=5):
    response = requests.get(
        f"{BASE_URL}/repos/{repo}/commits",
        headers=get_headers(),
        params={"per_page": limit},
        timeout=15
    )
    response.raise_for_status()
    return response.json()


def get_latest_workflow_runs(repo, limit=10):
    response = requests.get(
        f"{BASE_URL}/repos/{repo}/actions/runs",
        headers=get_headers(),
        params={"per_page": limit},
        timeout=15
    )
    response.raise_for_status()
    return response.json()["workflow_runs"]


def main():
    print("DEVGUARDIAN GITHUB TEST")

    repo = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_REPO

    if not GITHUB_TOKEN or not repo:
        print("Missing GitHub token or repository name.")
        return

    try:
        repository = get_repository_info(repo)
        print("\nRepository:", repository["full_name"])

        commits = get_latest_commits(repo)
        print("\n--- LATEST COMMITS ---")

        for commit in commits:
            print(
                commit["sha"][:7],
                commit["commit"]["message"].splitlines()[0]
            )

        workflows = get_latest_workflow_runs(repo)
        print("\n--- GITHUB ACTIONS RUNS ---")

        if not workflows:
            print("No workflow runs found.")

        for run in workflows:
            print("Workflow:", run["name"])
            print("Status:", run["status"])
            print("Conclusion:", run["conclusion"])
            print("URL:", run["html_url"])

        print("\nGitHub API test completed!")

    except requests.exceptions.HTTPError as error:
        print("GitHub HTTP error:", error)
        if error.response is not None:
            print(error.response.text[:500])

    except requests.exceptions.RequestException as error:
        print("Network error:", error)


if __name__ == "__main__":
    main()
