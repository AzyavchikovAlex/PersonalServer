from fastmcp import FastMCP

BUILTIN_ARITHMETIC_ID = "builtin-arithmetic"

arithmetic_mcp = FastMCP("arithmetic")


@arithmetic_mcp.tool
def multiply_by_two(x: float) -> float:
    """Multiply a number by two."""
    return x * 2


@arithmetic_mcp.tool
def divide(a: float, b: float) -> float:
    """Divide a by b."""
    if b == 0:
        raise ValueError("Division by zero")
    return a / b
