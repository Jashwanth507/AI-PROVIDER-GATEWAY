import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatCompact } from "@/hooks/use-usage";

export interface TrendPoint {
  label: string;
  requests: number;
  failed: number;
}

/** Stacked daily bars: successful vs failed requests. */
export function UsageTrendChart({ data, height = 224 }: { data: TrendPoint[]; height?: number }) {
  const series = data.map((point) => ({
    label: point.label,
    ok: Math.max(0, point.requests - point.failed),
    failed: point.failed,
  }));
  return (
    <div style={{ height }} className="w-full" role="img" aria-label="Daily requests chart">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={series} barCategoryGap="20%">
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
          <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={11} minTickGap={16} />
          <YAxis
            tickLine={false}
            axisLine={false}
            fontSize={11}
            width={36}
            allowDecimals={false}
            tickFormatter={(value: number) => formatCompact(value)}
          />
          <Tooltip
            cursor={{ fill: "hsl(var(--muted))" }}
            contentStyle={{
              background: "hsl(var(--popover))",
              border: "1px solid hsl(var(--border))",
              borderRadius: 8,
              fontSize: 12,
              color: "hsl(var(--popover-foreground))",
            }}
          />
          <Bar dataKey="ok" name="Successful" stackId="r" fill="hsl(var(--brand))" radius={[0, 0, 0, 0]} />
          <Bar dataKey="failed" name="Failed" stackId="r" fill="hsl(var(--destructive))" radius={[3, 3, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
