"""
Copy the API's settings from .env into AWS SSM Parameter Store (as encrypted SecureStrings).

The EC2 instance reads every parameter under /<app>/ when it (re)starts the container,
so this is the only place production secrets live. Re-run it after changing a value, then
redeploy (or run `sudo /usr/local/bin/askdocs-deploy` on the instance) to apply it.

    python scripts/aws_put_secrets.py --region us-east-2
    python scripts/aws_put_secrets.py --region us-east-2 --dry-run   # show what would be set

Needs the AWS CLI, signed in to your account.
"""

import argparse
import secrets
import subprocess
import sys

from dotenv import dotenv_values

# Settings the API needs in production, with defaults for the optional ones.
REQUIRED = ["DATABASE_URL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"]
OPTIONAL_DEFAULTS = {
    "LLM_PROVIDER": "anthropic",
    "LLM_MODEL": None,
    "RETRIEVAL_MODE": "vector",
    "RERANKER": "none",
    "COHERE_API_KEY": None,
    "MIN_SIMILARITY": "0.30",
    "TOP_K": "6",
    "RATE_LIMIT_PER_10MIN": "20",
    "LLM_PRICE_IN_PER_M": None,
    "LLM_PRICE_OUT_PER_M": None,
    "EMBED_PRICE_PER_M": "0.02",
    "RERANK_PRICE_PER_SEARCH": None,
    "ADMIN_TOKEN": None,
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", required=True)
    ap.add_argument("--app", default="askdocs", help="SSM path prefix (the stack's AppName)")
    ap.add_argument("--env-file", default=".env")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    env = {k: v for k, v in dotenv_values(args.env_file).items() if v}
    missing = [k for k in REQUIRED if k not in env]
    if missing:
        sys.exit(f"Missing in {args.env_file}: {', '.join(missing)}")

    values = {k: env[k] for k in REQUIRED}
    for key, default in OPTIONAL_DEFAULTS.items():
        if env.get(key) or default:
            values[key] = env.get(key) or default

    if "ADMIN_TOKEN" not in values:
        values["ADMIN_TOKEN"] = secrets.token_urlsafe(24)
        print(f"Generated ADMIN_TOKEN (save it; the admin page asks for it): {values['ADMIN_TOKEN']}")
    if not (values.get("LLM_PRICE_IN_PER_M") and values.get("LLM_PRICE_OUT_PER_M")):
        print("Note: LLM_PRICE_IN_PER_M / LLM_PRICE_OUT_PER_M aren't set, so the admin page's "
              "cost numbers will only include embeddings.")

    for key, value in values.items():
        name = f"/{args.app}/{key}"
        shown = value if key in OPTIONAL_DEFAULTS and "KEY" not in key and "TOKEN" not in key \
            else value[:4] + "…"
        print(f"{'would set' if args.dry_run else 'setting'} {name} = {shown}")
        if args.dry_run:
            continue
        subprocess.run(
            ["aws", "ssm", "put-parameter", "--region", args.region, "--name", name,
             "--type", "SecureString", "--overwrite", "--value", value],
            check=True, stdout=subprocess.DEVNULL,
        )
    print("Done." if not args.dry_run else "Dry run only; nothing was changed.")


if __name__ == "__main__":
    main()
