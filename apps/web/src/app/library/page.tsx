import { DiscourseLibrary } from "@/components/library/discourse-library";

export default function LibraryPage() {
  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-1">
        <h1 className="font-serif text-[30px] leading-[38px] font-semibold tracking-[-0.25px] text-on-surface text-balance sm:text-[40px] sm:leading-[48px] sm:tracking-[-0.5px]">
          Discourse Library &amp; Pipeline
        </h1>
        <p className="max-w-2xl text-[17px] leading-[28px] text-on-surface-variant text-pretty">
          Browse uploaded discourses, track Hindi and Marathi transcription, and
          make them searchable.
        </p>
      </section>
      <DiscourseLibrary />
    </div>
  );
}
