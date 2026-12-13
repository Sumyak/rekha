import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Field } from "./Field";
import { Input } from "./Input";

describe("Field", () => {
  it("ties the label to the control", () => {
    render(<Field label="Email">{(control) => <Input {...control} />}</Field>);
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
  });

  it("describes the control by its hint and error, and says 'Error', not only red", () => {
    render(
      <Field label="Email" hint="The one you sign in with" error="Not an email address">
        {(control) => <Input {...control} />}
      </Field>,
    );
    const input = screen.getByLabelText("Email");
    expect(input).toHaveAccessibleDescription(
      "The one you sign in with Error: Not an email address",
    );
    expect(input).toBeInvalid();
  });
});
