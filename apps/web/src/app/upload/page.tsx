import { UploadDiscourse } from "@/components/upload/upload-discourse";

export default function UploadPage() {
  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-1">
        <h1 className="font-serif text-[30px] leading-[38px] font-semibold tracking-[-0.25px] text-on-surface text-balance sm:text-[40px] sm:leading-[48px] sm:tracking-[-0.5px]">
          Upload Discourse Audio
        </h1>
        <p className="max-w-2xl text-[17px] leading-[28px] text-on-surface-variant text-pretty">
          Upload spiritual recordings up to 1 GB to prepare them for
          transcription and search.
        </p>
      </section>
      <UploadDiscourse />
    </div>
  );
}
