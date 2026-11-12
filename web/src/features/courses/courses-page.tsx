import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { Link } from "@tanstack/react-router";
import {
  archiveCourseMutation,
  createCourseMutation,
  listCoursesOptions,
  listCoursesQueryKey,
} from "@studypilot/api-client/react-query";
import type { CourseOut } from "@studypilot/api-client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { Problem } from "@/lib/api";
import {
  LETTERS,
  courseResolver,
  emptyCourse,
  mapServerField,
  toBody,
  type CourseFormValues,
  type CourseParsed,
} from "./schema";

export function CoursesPage() {
  const { data, isPending, isError } = useQuery(listCoursesOptions());
  return (
    <>
      <h1 className="mb-4 text-xl font-semibold">Courses</h1>
      {isPending && <p>Loading...</p>}
      {isError && <p role="alert">Could not load courses.</p>}
      {data &&
        (data.length === 0 ? (
          <p className="mb-6">No courses yet. Add one below.</p>
        ) : (
          <ul className="mb-6 grid gap-2">
            {data.map((c) => (
              <CourseRow key={c.id} course={c} />
            ))}
          </ul>
        ))}
      <CourseForm />
    </>
  );
}

function CourseRow({ course }: { course: CourseOut }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const archive = useMutation({
    ...archiveCourseMutation(),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: listCoursesQueryKey() }),
  });
  const details = [
    course.term,
    course.credits && `${course.credits} credits`,
    course.target_letter && `Target ${course.target_letter}`,
  ].filter(Boolean);
  return (
    <li className="flex flex-wrap items-center gap-3 rounded-lg border p-3">
      <div className="mr-auto">
        <Link
          to="/courses/$id"
          params={{ id: course.id }}
          className="font-medium underline-offset-4 hover:underline"
        >
          {course.code}
          {course.title && ` ${course.title}`}
        </Link>
        <div className="text-sm text-muted-foreground">
          {details.join(" · ")}
        </div>
      </div>
      {confirming ? (
        <>
          <span className="text-sm">Archive {course.code}?</span>
          <Button
            variant="destructive"
            size="sm"
            disabled={archive.isPending}
            onClick={() => archive.mutate({ path: { course_id: course.id } })}
          >
            Confirm archive
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setConfirming(false)}
          >
            Cancel
          </Button>
        </>
      ) : (
        <Button
          variant="outline"
          size="sm"
          onClick={() => setConfirming(true)}
          aria-label={`Archive ${course.code}`}
        >
          Archive
        </Button>
      )}
      {archive.isError && (
        <p role="alert" className="w-full text-sm text-destructive">
          Could not archive the course.
        </p>
      )}
    </li>
  );
}

function CourseForm() {
  const queryClient = useQueryClient();
  const mutation = useMutation(createCourseMutation());
  const { register, handleSubmit, setError, reset, formState } = useForm<
    CourseFormValues,
    unknown,
    CourseParsed
  >({ resolver: courseResolver, defaultValues: emptyCourse });
  const { errors } = formState;

  const onSubmit = async (values: CourseParsed) => {
    try {
      await mutation.mutateAsync({ body: toBody(values) });
      reset(emptyCourse);
      await queryClient.invalidateQueries({ queryKey: listCoursesQueryKey() });
    } catch (error) {
      const problem = error as Problem;
      if (problem.status === 409) {
        setError("root", {
          message: "You already have this course for this term.",
        });
        return;
      }
      let shown = false;
      for (const e of problem.errors ?? []) {
        const name = mapServerField(e.field);
        if (name) {
          setError(name, { message: e.message });
          shown = true;
        }
      }
      if (!shown) {
        setError("root", {
          message: problem.detail ?? problem.title ?? "Could not add course.",
        });
      }
    }
  };

  const field = (
    name: keyof CourseFormValues,
    label: string,
    input: React.ReactNode,
  ) => (
    <div className="grid gap-1.5">
      <Label htmlFor={name}>{label}</Label>
      {input}
      {errors[name] && (
        <p role="alert" className="text-sm text-destructive">
          {errors[name]?.message}
        </p>
      )}
    </div>
  );

  return (
    <form
      onSubmit={handleSubmit(onSubmit)}
      noValidate
      aria-label="Add course"
      className="grid max-w-md gap-4"
    >
      <h2 className="font-semibold">Add a course</h2>
      {field(
        "code",
        "Code",
        <Input id="code" placeholder="SOEN 6441" {...register("code")} />,
      )}
      {field(
        "term",
        "Term (YYYY-winter, YYYY-summer or YYYY-fall)",
        <Input id="term" placeholder="2026-fall" {...register("term")} />,
      )}
      {field(
        "title",
        "Title (optional)",
        <Input id="title" {...register("title")} />,
      )}
      {field(
        "credits",
        "Credits (optional)",
        <Input
          id="credits"
          inputMode="decimal"
          placeholder="4.0"
          {...register("credits")}
        />,
      )}
      {field(
        "target_letter",
        "Target letter (optional)",
        <select
          id="target_letter"
          className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm"
          {...register("target_letter")}
        >
          <option value="">None</option>
          {LETTERS.map((l) => (
            <option key={l} value={l}>
              {l}
            </option>
          ))}
        </select>,
      )}
      {errors.root && (
        <p role="alert" className="text-sm text-destructive">
          {errors.root.message}
        </p>
      )}
      <div>
        <Button type="submit" disabled={mutation.isPending}>
          Add course
        </Button>
      </div>
    </form>
  );
}
