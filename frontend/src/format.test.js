import { describe, expect, it } from "vitest";
import { responseErrorMessage } from "./format";

describe("responseErrorMessage", () => {
  it("joins FastAPI validation errors into one string", () => {
    const message = responseErrorMessage(
      { detail: [{ msg: "Field required" }, { msg: "Input should be a valid date" }] },
      "Request failed",
    );
    expect(message).toBe("Field required; Input should be a valid date");
  });

  it("uses the fallback when the body has no detail", () => {
    expect(responseErrorMessage({}, "Request failed")).toBe("Request failed");
  });
});
