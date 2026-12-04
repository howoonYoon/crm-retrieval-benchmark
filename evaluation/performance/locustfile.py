from locust import HttpUser, between, task


CASE_QUESTION = "What is the current status and priority of Salesforce Case 500000000000001AAA?"


class ChatUser(HttpUser):
    wait_time = between(1, 1)

    @task
    def ask_about_case(self):
        with self.client.post(
            "/chat",
            json={"question": CASE_QUESTION},
            timeout=130,
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}" if response.status_code else "Transport error")
                return
            try:
                payload = response.json()
                if payload.get("session_id") and payload.get("answer"):
                    return
            except ValueError:
                pass
            response.failure("Invalid chat response")
