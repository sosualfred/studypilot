import { z } from "zod";
import type { Resolver } from "react-hook-form";
import type { CourseIn } from "@studypilot/api-client";

export const LETTERS = ["A+", "A", "A-", "B+", "B", "B-", "C", "F"] as const;

export const courseSchema = z.object({
  code: z.string().trim().min(1, "Enter a course code").max(32, "Too long"),
  term: z
    .string()
    .trim()
    .toLowerCase()
    .regex(/^\d{4}-(winter|summer|fall)$/, "Use YYYY-winter, summer or fall"),
  title: z.string().trim().max(200, "Too long"),
  credits: z
    .string()
    .trim()
    .refine(
      (v) => v === "" || (/^\d+(\.\d+)?$/.test(v) && +v >= 0.1 && +v <= 20),
      "Credits must be between 0.1 and 20",
    ),
  target_letter: z.string(),
});

export type CourseFormValues = z.input<typeof courseSchema>;
export type CourseParsed = z.output<typeof courseSchema>;

export const emptyCourse: CourseFormValues = {
  code: "",
  term: "",
  title: "",
  credits: "",
  target_letter: "",
};

/** Small resolver so we need no extra dependency. */
export const courseResolver: Resolver<
  CourseFormValues,
  unknown,
  CourseParsed
> = async (values) => {
  const result = courseSchema.safeParse(values);
  if (result.success) return { values: result.data, errors: {} };
  const errors: Record<string, { type: string; message: string }> = {};
  for (const issue of result.error.issues) {
    const key = String(issue.path[0]);
    errors[key] ??= { type: issue.code, message: issue.message };
  }
  return { values: {}, errors };
};

export function toBody(v: CourseParsed): CourseIn {
  return {
    code: v.code,
    term: v.term,
    ...(v.title && { title: v.title }),
    ...(v.credits && { credits: v.credits }),
    ...(v.target_letter && { target_letter: v.target_letter }),
  };
}

export function mapServerField(field: string): keyof CourseFormValues | null {
  const name = field.replace(/^body\./, "");
  return name in emptyCourse ? (name as keyof CourseFormValues) : null;
}
