import { inputRows } from "@/lib/format";
import type { ActionDetail } from "@/lib/types";

export function InputTable({ input }: { input: ActionDetail["input"] }) {
  if (input === null) return <p className="text-quiet">Atlas did not store this input.</p>;
  const rows = inputRows(input).filter((row) => row.path);
  if (rows.length === 0) return <p className="text-quiet">The input is empty.</p>;
  return (
    <table className="w-full text-left">
      <thead className="sr-only">
        <tr>
          <th>Field</th>
          <th>Value</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.path} className="border-t border-rule align-top first:border-0">
            <th scope="row" className="data w-2/5 py-2 pr-4 font-normal text-quiet">
              {row.path}
            </th>
            <td className={row.hidden ? "py-2 font-semibold text-hold" : "data py-2"}>
              {row.value}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
