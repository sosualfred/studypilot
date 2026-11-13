import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { Link } from "@tanstack/react-router";
import { BookOpenIcon, PlusIcon } from "lucide-react";
import { toast } from "sonner";
import {
  archiveCourseMutation,
  createCourseMutation,
  getMeOptions,
  listCoursesOptions,
  listCoursesQueryKey,
} from "@studypilot/api-client/react-query";
import type { CourseOut } from "@studypilot/api-client";
import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { problemMessage, type Problem } from "@/lib/api";
import { termOf, toLocal } from "@/lib/time";
import { cn } from "@/lib/utils";
import { ConfirmArchive } from "./confirm-archive";
import { newestTermFirst, plural, termLabel } from "./format";
import { Section } from "./section";
import { TAP, TAP_SELECT } from "./touch";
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
  const [adding, setAdding] = useState(false);
  // Set once the form has closed, so New course comes back focused and the focus is not lost.
  const [closed, setClosed] = useState(false);
  const close = () => {
    setAdding(false);
    setClosed(true);
  };
  const empty = data?.length === 0;
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Courses"
        description="Grades, outlines and materials for each course."
        actions={
          data &&
          !empty &&
          !adding && (
            <Button
              className={TAP}
              autoFocus={closed}
              onClick={() => setAdding(true)}
            >
              <PlusIcon />
              New course
            </Button>
          )
        }
      />
      {isPending && <p>Loading...</p>}
      {isError && <p role="alert">Could not load courses.</p>}
      {empty && (
        <EmptyState
          icon={BookOpenIcon}
          title="No courses yet"
          description="Add your first course to track its grades, deadlines and materials."
        />
      )}
      {(adding || empty) && (
        <CourseForm
          autoFocus={adding}
          onAdded={close}
          onCancel={empty ? undefined : close}
        />
      )}
      {data && !empty && <CourseList courses={data} />}
    </div>
  );
}

/** Courses by term, newest first. Within a term they keep the API's order, by code. */
function CourseList({ courses }: { courses: CourseOut[] }) {
  const terms = [...new Set(courses.map((c) => c.term))].sort(newestTermFirst);
  return (
    <div className="grid gap-6">
      {terms.map((term) => (
        <section
          key={term}
          aria-labelledby={`term-${term}`}
          className="grid gap-3"
        >
          <h2
            id={`term-${term}`}
            className="text-sm font-medium text-muted-foreground"
          >
            {termLabel(term)}
          </h2>
          <ul className="grid gap-3 sm:grid-cols-2">
            {courses
              .filter((c) => c.term === term)
              .map((c) => (
                <CourseCard key={c.id} course={c} />
              ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function CourseCard({ course }: { course: CourseOut }) {
  const queryClient = useQueryClient();
  const archive = useMutation({
    ...archiveCourseMutation(),
    onSuccess: () => {
      toast.success(`Archived ${course.code}.`);
      return queryClient.invalidateQueries({ queryKey: listCoursesQueryKey() });
    },
  });
  const details = [
    course.credits && plural(Number(course.credits), "credit"),
    course.target_letter && `Target ${course.target_letter}`,
  ].filter(Boolean);
  return (
    // The link's ::after covers the card, so the whole card opens the course.
    <li className="relative flex items-start gap-2 rounded-xl bg-card p-4 text-card-foreground ring-1 ring-foreground/10 transition-colors hover:bg-muted/50 has-[a:focus-visible]:ring-3 has-[a:focus-visible]:ring-ring/50">
      <div className="grid min-w-0 flex-1 gap-1">
        <Link
          to="/courses/$id"
          params={{ id: course.id }}
          className="grid gap-0.5 outline-none after:absolute after:inset-0 after:rounded-xl"
        >
          <span className="font-semibold">{course.code}</span>
          {course.title && (
            <span className="text-sm wrap-break-word text-muted-foreground">
              {course.title}
            </span>
          )}
        </Link>
        {details.length > 0 && (
          <p className="text-sm text-muted-foreground">{details.join(" · ")}</p>
        )}
        {archive.isError && (
          <p role="alert" className="text-sm text-destructive">
            {problemMessage(archive.error, "Could not archive the course.")}
          </p>
        )}
      </div>
      <ConfirmArchive
        name={course.code}
        disabled={archive.isPending}
        className="relative z-10 -mt-1.5 -mr-1.5"
        onConfirm={() => archive.mutate({ path: { course_id: course.id } })}
      >
        {`It leaves your course list, and ${course.code} cannot be added again for ${termLabel(course.term)}. There is no undo yet.`}
      </ConfirmArchive>
    </li>
  );
}

function CourseForm({
  autoFocus,
  onAdded,
  onCancel,
}: {
  autoFocus: boolean;
  onAdded: () => void;
  /** Shows a Cancel button. None while the form is all there is on the page. */
  onCancel?: () => void;
}) {
  const queryClient = useQueryClient();
  const me = useQuery(getMeOptions());
  const mutation = useMutation(createCourseMutation());
  // Most courses are added for the term in progress, so the form starts there.
  const [defaults] = useState<CourseFormValues>(() => ({
    ...emptyCourse,
    term: termOf(
      toLocal(Date.now(), me.data?.user.timezone ?? "America/Toronto").date,
    ),
  }));
  const { register, handleSubmit, setError, reset, formState } = useForm<
    CourseFormValues,
    unknown,
    CourseParsed
  >({ resolver: courseResolver, defaultValues: defaults });
  const { errors } = formState;

  const onSubmit = async (values: CourseParsed) => {
    let course: CourseOut;
    try {
      course = await mutation.mutateAsync({ body: toBody(values) });
    } catch (error) {
      const problem = error as Problem;
      if (problem.status === 409) {
        setError("root", {
          message:
            "You already have this course for this term. Archived courses count too.",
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
          message: problemMessage(error, "Could not add course."),
        });
      }
      return;
    }
    toast.success(`Added ${course.code}.`);
    reset(defaults);
    // Closed before the list refreshes, so New course is back, and focused, when it does.
    onAdded();
    await queryClient.invalidateQueries({ queryKey: listCoursesQueryKey() });
  };

  /** A labelled input. Its hint and error describe it, so a screen reader reads them with it. */
  const field = (
    name: keyof CourseFormValues,
    label: string,
    input: (aria: React.AriaAttributes) => React.ReactNode,
    { hint, className }: { hint?: string; className?: string } = {},
  ) => {
    const error = errors[name]?.message;
    const describedBy = [hint && `${name}-hint`, error && `${name}-error`]
      .filter(Boolean)
      .join(" ");
    return (
      <div className={cn("grid content-start gap-1.5", className)}>
        <Label htmlFor={name}>{label}</Label>
        {input({
          "aria-invalid": error ? true : undefined,
          "aria-describedby": describedBy || undefined,
        })}
        {hint && (
          <p id={`${name}-hint`} className="text-xs text-muted-foreground">
            {hint}
          </p>
        )}
        {error && (
          <p
            id={`${name}-error`}
            role="alert"
            className="text-sm text-destructive"
          >
            {error}
          </p>
        )}
      </div>
    );
  };

  return (
    <Section id="add-course" title="Add a course">
      <form
        onSubmit={handleSubmit(onSubmit)}
        noValidate
        aria-labelledby="add-course"
        className="grid gap-4"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {field("code", "Code", (aria) => (
            <Input
              id="code"
              className={TAP}
              placeholder="SOEN 6441"
              autoFocus={autoFocus}
              {...aria}
              {...register("code")}
            />
          ))}
          {field(
            "term",
            "Term",
            (aria) => (
              <Input
                id="term"
                className={TAP}
                placeholder="2026-fall"
                {...aria}
                {...register("term")}
              />
            ),
            { hint: "YYYY-winter, YYYY-summer or YYYY-fall" },
          )}
          {field(
            "title",
            "Title (optional)",
            (aria) => (
              <Input
                id="title"
                className={TAP}
                {...aria}
                {...register("title")}
              />
            ),
            { className: "sm:col-span-2" },
          )}
          {field("credits", "Credits (optional)", (aria) => (
            <Input
              id="credits"
              inputMode="decimal"
              className={TAP}
              placeholder="4"
              {...aria}
              {...register("credits")}
            />
          ))}
          {field("target_letter", "Target letter (optional)", (aria) => (
            <NativeSelect
              id="target_letter"
              className={cn("w-full", TAP_SELECT)}
              {...aria}
              {...register("target_letter")}
            >
              <NativeSelectOption value="">None</NativeSelectOption>
              {LETTERS.map((l) => (
                <NativeSelectOption key={l} value={l}>
                  {l}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          ))}
        </div>
        {errors.root && (
          <p role="alert" className="text-destructive">
            {errors.root.message}
          </p>
        )}
        <div className="grid gap-2 sm:flex">
          <Button type="submit" className={TAP} disabled={mutation.isPending}>
            Add course
          </Button>
          {onCancel && (
            <Button
              type="button"
              variant="ghost"
              className={TAP}
              onClick={onCancel}
            >
              Cancel
            </Button>
          )}
        </div>
      </form>
    </Section>
  );
}
