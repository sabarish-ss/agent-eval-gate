import copy

# Sample in-memory order database used for every isolated eval run
ORDERS = {
    "1041": {"item": "Wireless mouse", "status": "shipped"},
    "1042": {"item": "Headphones", "status": "processing"},
    "1043": {"item": "USB-C charger", "status": "processing"},
}


class Store:
    """Isolated per-run order store so concurrent eval threads never share state."""

    def __init__(self):
        self.orders = copy.deepcopy(ORDERS)

    def call(self, name: str, args: dict) -> dict | list[dict]:
        """Executes a tool by name and returns a JSON-serializable result."""
        if name == "list_orders":
            return [{"order_id": k, **v} for k, v in self.orders.items()]

        order_id = str(args.get("order_id", ""))
        order = self.orders.get(order_id)
        if not order:
            return {"error": "order not found"}

        if name == "get_order":
            return {"order_id": order_id, **order}

        if name == "cancel_order":
            if order["status"] != "processing":
                return {"error": f"cannot cancel, status is {order['status']}"}
            order["status"] = "cancelled"
            return {"ok": True, "order_id": order_id, "status": "cancelled"}

        return {"error": "unknown tool"}


def make_langchain_tools(store: Store, calls: list[dict]) -> list:
    """Wraps Store methods as LangChain @tool functions and logs every invocation."""
    from langchain_core.tools import tool

    @tool
    def list_orders() -> list[dict]:
        """List the current customer's orders, oldest first."""
        calls.append({"name": "list_orders", "args": {}})
        return store.call("list_orders", {})

    @tool
    def get_order(order_id: str) -> dict:
        """Get one order by order_id."""
        args = {"order_id": order_id}
        calls.append({"name": "get_order", "args": args})
        return store.call("get_order", args)

    @tool
    def cancel_order(order_id: str) -> dict:
        """Cancel one order by order_id."""
        args = {"order_id": order_id}
        calls.append({"name": "cancel_order", "args": args})
        return store.call("cancel_order", args)

    return [list_orders, get_order, cancel_order]
