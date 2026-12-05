// GENERATED from schema/room-protocol.schema.json by scripts/codegen.mjs. Do not edit.
import { z } from "zod";

export const roomMessageSchema = z
  .any()
  .superRefine((x, ctx) => {
    const schemas = [
      z
        .object({
          type: z.literal("state"),
          phase: z.enum(["draw", "prep", "part", "ended"]),
          part: z
            .union([
              z.string().regex(new RegExp("^[a-z0-9]+(_[a-z0-9]+)*$")),
              z.null(),
            ])
            .describe("The Part under way, or null outside a Part."),
          started_at: z
            .number()
            .int()
            .gte(0)
            .describe("Server time, in milliseconds since the Unix epoch."),
          sent_at: z
            .number()
            .int()
            .gte(0)
            .describe(
              "When the agent sent this message. The browser uses it to estimate its clock offset and to drop a state older than one it already has.",
            ),
          deadline: z
            .union([
              z
                .number()
                .int()
                .gte(0)
                .describe("Server time, in milliseconds since the Unix epoch."),
              z.null(),
            ])
            .describe(
              "When this phase ends at the latest, or null if no clock runs.",
            ),
          draws: z
            .array(
              z
                .object({
                  part: z
                    .string()
                    .regex(new RegExp("^[a-z0-9]+(_[a-z0-9]+)*$")),
                  cards: z
                    .array(
                      z
                        .object({
                          item_id: z.string().min(1),
                          candidate_brief: z.string(),
                        })
                        .strict()
                        .describe(
                          "One Item offered in a Draw, as the Candidate sees it.",
                        ),
                    )
                    .min(1),
                })
                .strict(),
            )
            .describe("The Draw of every Part that has one."),
          chosen: z
            .record(z.string(), z.string().min(1))
            .describe(
              "The Item the Candidate kept for each Part so far, by Part key.",
            ),
        })
        .strict()
        .describe(
          "The whole Mock state. The agent sends it again after every change.",
        ),
      z
        .object({ type: z.literal("examiner_typing"), typing: z.boolean() })
        .strict()
        .describe("The Examiner is working on a reply (or has stopped)."),
      z
        .object({
          type: z.literal("choose_item"),
          part: z.string().regex(new RegExp("^[a-z0-9]+(_[a-z0-9]+)*$")),
          item_id: z.string().min(1),
        })
        .strict()
        .describe("The Candidate keeps one Item of a Draw."),
      z
        .object({ type: z.literal("ready") })
        .strict()
        .describe("The Candidate is ready, which ends Prep Time early."),
      z
        .object({ type: z.literal("typing") })
        .strict()
        .describe("The Candidate is typing."),
      z
        .object({ type: z.literal("done") })
        .strict()
        .describe("The Candidate has finished their monologue."),
    ];
    const { errors, failed } = schemas.reduce<{
      errors: z.core.$ZodIssue[];
      failed: number;
    }>(
      ({ errors, failed }, schema) =>
        ((result) =>
          result.error
            ? {
                errors: [...errors, ...result.error.issues],
                failed: failed + 1,
              }
            : { errors, failed })(schema.safeParse(x)),
      { errors: [], failed: 0 },
    );
    const passed = schemas.length - failed;
    if (passed !== 1) {
      ctx.addIssue(
        errors.length
          ? {
              path: [],
              code: "invalid_union",
              errors: [errors],
              message:
                "Invalid input: Should pass single schema. Passed " + passed,
            }
          : {
              path: [],
              code: "custom",
              errors: [errors],
              message:
                "Invalid input: Should pass single schema. Passed " + passed,
            },
      );
    }
  })
  .describe(
    "A message on the `mock` topic of a Session room, as JSON in a LiveKit text stream. The agent sends `state` and `examiner_typing`; the Candidate's browser sends `choose_item`, `ready`, `typing` and `done`. Turns travel as plain text on the `chat` topic. No message ever carries Examiner-only Data: a Draw card has the Candidate-facing brief only.",
  );
export type RoomMessage = z.infer<typeof roomMessageSchema>;
