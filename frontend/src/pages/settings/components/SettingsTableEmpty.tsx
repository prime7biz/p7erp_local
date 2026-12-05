import { listPageEmptyClass } from "@/components/app/listPageLayout";
import type { ReactNode } from "react";

type SettingsTableEmptyProps = {
  message: string;
  /** When rendered inside a table body */
  colSpan?: number;
  action?: ReactNode;
  className?: string;
};

/** Consistent empty state for Settings tables and panels. */
export function SettingsTableEmpty({ message, colSpan, action, className = "" }: SettingsTableEmptyProps) {
  const body = (
    <div className={`${listPageEmptyClass} ${className}`}>
      <p className="text-sm text-text-muted">{message}</p>
      {action ? <div className="mt-3 flex justify-center">{action}</div> : null}
    </div>
  );

  if (typeof colSpan === "number") {
    return (
      <tr>
        <td colSpan={colSpan} className="p-0">
          {body}
        </td>
      </tr>
    );
  }

  return body;
}
