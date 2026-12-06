import logging

import azure.functions as func

from sentinel.runner import handle_batch

app = func.FunctionApp()


# Sessions: the host holds an exclusive lock on one session (one landing zone)
# at a time, so a landing zone never has two agent runs in parallel.
# Cardinality MANY: events already waiting in the session are handled together.
@app.function_name(name="inbox")
@app.service_bus_queue_trigger(
    arg_name="messages",
    queue_name="inbox",
    connection="ServiceBusConnection",
    is_sessions_enabled=True,
    cardinality=func.Cardinality.MANY,
)
def inbox(messages: list[func.ServiceBusMessage]) -> None:
    session_id = getattr(messages[0], "session_id", None) if messages else None
    logging.info("Inbox: %d message(s) in session %s", len(messages), session_id)
    handle_batch([m.get_body() for m in messages], session_id=session_id)
