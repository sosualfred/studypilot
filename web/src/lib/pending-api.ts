/**
 * `GET /api/usage` from docs/API.md, which no backend task builds yet. Typed by hand and sent
 * through the generated client, so the same-origin setup applies. The `_id` matches the
 * operationId it will generate, so the SSE invalidation map keeps working.
 * ponytail: delete this file once `just gen-client` emits getUsage, and import that instead.
 */
import { queryOptions } from "@tanstack/react-query";
import { client } from "@studypilot/api-client/client";

/** One row of the `budgets` table; `feature` is "_total" for the overall cap. */
export type BudgetLine = {
  feature: string;
  limit_usd: string;
  spent_usd: string;
};

export type Usage = {
  month: string;
  total: BudgetLine;
  features: BudgetLine[];
};

export const getUsageOptions = (month: string) =>
  queryOptions({
    queryKey: [{ _id: "getUsage", query: { month } }],
    queryFn: async ({ signal }) => {
      const { data } = await client.get<{ 200: Usage }, unknown, true>({
        url: "/api/usage",
        query: { month },
        signal,
        throwOnError: true,
      });
      return data;
    },
  });
