"""Issue a development token for the configured sample agent."""
import os

from gateway.identity import Identity, issue_token

if __name__ == "__main__":
    key = os.environ.get("TOOLGATE_SIGNING_KEY", "").encode()
    print(issue_token(Identity("finance-agent", "finance-user"), key))
