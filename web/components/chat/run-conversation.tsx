"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";

import { Composer } from "@/components/chat/composer";
import { VoiceButton } from "@/components/chat/voice-button";
import { ConversationLayout } from "@/components/chat/conversation-layout";
import { useLiveExportSync } from "@/components/export/use-live-export-sync";
import { Dock } from "@/components/chat/dock";
import { OutputCards } from "@/components/chat/output-cards";
import { RunApprovals } from "@/components/chat/run-approvals";
import { RunDock } from "@/components/chat/run-dock";
import { KeyGateNotice } from "@/components/chat/key-gate-notice";
import { PastRunTurn } from "@/components/chat/past-run-turn";
import { InterviewMessages } from "@/components/chat/interview-messages";
import { StageBadge } from "@/components/chat/stage-badge";
import { QuickReplies } from "@/components/chat/quick-replies";
import { RunNote, StartRunButton } from "@/components/chat/run-notice";
import { RunMessageBody } from "@/components/chat/run-message";
import { UserBubble } from "@/components/chat/user-bubble";
import { useAnswerActions } from "@/components/chat/use-answer-actions";
import { useRunPrompts } from "@/components/chat/use-run-prompts";
import { useRefreshIdea, useStartRunAction, useStopRunAction } from "@/components/chat/use-run-actions";
import { isKillSwitchRunError, isLlmBlocked, KILL_SWITCH_TITLE, showKillSwitchToast } from "@/lib/keys/readiness";
import { usePhaseReview } from "@/lib/plan/use-plan-state";
import { queryKeys } from "@/lib/api/queries/keys";
import { useSTTTranscription } from "@/lib/stt/use-stt-transcription";
import { useKeyGate } from "@/lib/api/queries/use-key-gate";
import { useInterview } from "@/lib/api/queries/use-interview";
import { useResearch } from "@/lib/api/queries/use-research";
import { useSuggestions } from "@/lib/api/queries/use-suggestions";
import { useRunSync } from "@/lib/api/queries/use-run-sync";
import type { components } from "@/lib/api/schema";
import { useWorkspaceId } from "@/lib/api/use-workspace-id";
import { pickedLabel } from "@/lib/chat/choice";
import { SCORER_NODE, finishedResearchSteps, runActivity } from "@/lib/events/activity";
import { isActiveStatus, isTerminalStatus } from "@/lib/events/reducer";
import { outputStarts } from "@/lib/events/output-starts";
import { useRunEvents } from "@/lib/events/use-run-events";
import { stepCounter } from "@/lib/events/work-summary";
import { countQuestions, splitSegments } from "@/lib/interview/segments";
import { buildInterviewThread, endsWithAgentQuestion, groupByRun } from "@/lib/interview/thread";
import { answerSchema, pickValue, textValue, toAnswer, type AnswerFormValues } from "@/lib/schemas/answer";
import { acceptedFor } from "@/lib/scores/decision";
import { useReportRunBusy } from "@/lib/workspace/run-activity";
import { useWorkspacePanels } from "@/lib/workspace/workspace-panels";

type Idea = components["schemas"]["Idea"];
type RunView = components["schemas"]["RunView"];

const NO_ANSWER_PLACEHOLDER = "Nothing to answer right now";
const WORKING_PLACEHOLDER = "Metis is working…";
const APPROVAL_PLACEHOLDER = "Approve or reject above";
const ADVICE_PLACEHOLDER = "Decide above";
const SPEC_REVIEW_PLACEHOLDER = "Confirm the spec above";
const PHASE_REVIEW_PLACEHOLDER = "Approve the phases above";
const EXPORT_PLACEHOLDER = "Answer the export above";
const ANSWER_PLACEHOLDER = "Type your answer";
const NOOP = () => undefined;

/** Refetches the interview turns, the research and the scores when the run produces something new for them. */
function useRefetchOnProgress(ideaId: string, interruptCount: number, researchDone: number, scoreRunId: string | null, specVersionId: string | null) {
  const queryClient = useQueryClient();
  const workspaceId = useWorkspaceId();
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.interview(workspaceId, ideaId) });
  }, [queryClient, workspaceId, ideaId, interruptCount]);
  useEffect(() => {
    if (researchDone > 0) void queryClient.invalidateQueries({ queryKey: queryKeys.research(workspaceId, ideaId) });
  }, [queryClient, workspaceId, ideaId, researchDone]);
  // A new score run: the card, the history and the suggestions (the Advisor saves them just before).
  useEffect(() => {
    if (scoreRunId === null) return;
    void queryClient.invalidateQueries({ queryKey: queryKeys.latestScore(workspaceId, ideaId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.scoreHistory(workspaceId, ideaId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.suggestions(workspaceId, ideaId) });
  }, [queryClient, workspaceId, ideaId, scoreRunId]);
  // The Architect saved a draft and waits for the review: no event carries the spec, so read it.
  useEffect(() => {
    if (specVersionId === null) return;
    void queryClient.invalidateQueries({ queryKey: queryKeys.spec(workspaceId, ideaId) });
  }, [queryClient, workspaceId, ideaId, specVersionId]);
}

type PlaceholderInput = {
  answering: boolean;
  approval: boolean;
  advice: boolean;
  specReview: boolean;
  phaseReview: boolean;
  exportStep: boolean;
  canContinue: boolean;
  starting: boolean;
  active: boolean;
};

/** What the composer says: what it takes now, or why it waits. */
function composerPlaceholder({ answering, approval, advice, specReview, phaseReview, exportStep, canContinue, starting, active }: PlaceholderInput): string {
  if (answering) return ANSWER_PLACEHOLDER;
  if (approval) return APPROVAL_PLACEHOLDER;
  if (advice) return ADVICE_PLACEHOLDER;
  if (specReview) return SPEC_REVIEW_PLACEHOLDER;
  if (phaseReview) return PHASE_REVIEW_PLACEHOLDER;
  if (exportStep) return EXPORT_PLACEHOLDER;
  if (canContinue) return starting ? "Sending…" : "Continue this chat…";
  return active ? WORKING_PLACEHOLDER : NO_ANSWER_PLACEHOLDER;
}

interface RunConversationProps {
  idea: Idea;
  /** The newest run: the live one. */
  run: RunView;
  /** Earlier runs, oldest first, shown read-only above it. */
  history: readonly RunView[];
  /** The run whose message carries the output cards. */
  outputsRunId: string | null;
}

/** The newest run, live: the interview, the research, and a composer that answers the run's questions. */
export function RunConversation({ idea, run, history, outputsRunId }: RunConversationProps) {
  const refresh = useRefreshIdea(idea.id);
  // A refetch when the feed ends picks up the new stage, and a lost session redirects to sign-in.
  const { state, stream, sync } = useRunEvents(run.id, run, () => void refresh());
  const { stop, stopping, error: stopError } = useStopRunAction(run.id);
  const { start, pending: starting, error: startError } = useStartRunAction(idea.id);
  const answers = useAnswerActions(run.id, () => void refresh());
  const turns = useInterview(idea.id);
  const gate = useKeyGate();

  // The stream is primary; this poll only catches a pause or finish it did not deliver.
  useRunSync(run.id, state.status === "queued" || state.status === "running", sync);

  const interrupt = state.interrupt;
  const seq = state.interruptCount;
  const thread = useMemo(
    () => buildInterviewThread({ runId: run.id, turns: turns.data ?? [], interrupt, interruptSeq: seq, sent: answers.sent }),
    [run.id, turns.data, interrupt, seq, answers.sent],
  );
  // Each earlier run keeps its own questions; the live run takes the rest, so none are lost.
  const byRun = useMemo(() => groupByRun(thread.messages), [thread.messages]);
  const liveInterview = useMemo(() => {
    const earlier = new Set(history.map((past) => past.id));
    return thread.messages.filter((message) => !earlier.has(message.runId));
  }, [thread.messages, history]);
  const liveText = useMemo(() => splitSegments(state.segments, countQuestions(liveInterview)), [state.segments, liveInterview]);
  const researchDone = finishedResearchSteps(state);
  const specReviewId = interrupt?.kind === "spec_review" ? interrupt.specVersionId : null;
  useRefetchOnProgress(idea.id, seq, researchDone, state.scoreRunId, specReviewId);
  const { openOutput } = useWorkspacePanels();
  useLiveExportSync(idea.id, run.id, state);

  const form = useForm<AnswerFormValues>({ resolver: zodResolver(answerSchema), defaultValues: { text: "" } });
  const text = useWatch({ control: form.control, name: "text" });
  // "Something else" opens the composer for this interrupt only; the next question starts on options.
  const [otherSeq, setOtherSeq] = useState<number | null>(null);

  const streamLost = stream === "failed";
  const toastedKillSwitchRun = useRef<string | null>(null);
  useEffect(() => {
    if (state.status === "failed" && isKillSwitchRunError(state.error) && toastedKillSwitchRun.current !== run.id) {
      toastedKillSwitchRun.current = run.id;
      showKillSwitchToast();
    }
  }, [run.id, state.status, state.error]);
  const active = isActiveStatus(state.status) && !streamLost;
  const canContinue = isTerminalStatus(state.status);
  const canSubmitPrompt = canContinue && !starting && !isLlmBlocked(gate);
  const { awaiting, question, offered, approval, advice, specReview, phaseReview, exportStep, answeredHere, mode } = useRunPrompts({
    state,
    streamLost,
    turnsPending: turns.isPending,
    pendingQuestion: thread.pendingQuestion,
    answers,
    otherSeq,
  });
  const review = usePhaseReview(idea.id);
  useEffect(() => {
    if (phaseReview) review.sync(run.id, phaseReview.phases);
  }, [review, run.id, phaseReview]);
  const suggestions = useSuggestions(idea.id, advice !== null);
  const canAnswer = question !== null && !answers.pending && !gate.llmDisabled;
  const starts = outputStarts(state.steps, idea.stage);
  const researcherStarted = starts.researchStarted;
  const specStarted = specReviewId !== null || starts.specStarted;
  const planStarted = phaseReview !== null || starts.planStarted;
  const sourceCount = useResearch(idea.id, researcherStarted).data?.items.length ?? null;

  const placeholder = composerPlaceholder({
    answering: question !== null,
    approval: approval !== null,
    advice: advice !== null,
    specReview: specReview !== null,
    phaseReview: phaseReview !== null,
    exportStep: exportStep !== null,
    canContinue,
    starting,
    active,
  });

  const pick = (ids: readonly string[]) => {
    if (offered === null) return;
    answers.answer(seq, offered.text, { text: pickedLabel(offered.options, ids), value: pickValue(ids), picked: true });
  };

  const submit = form.handleSubmit((values) => {
    const answerText = toAnswer(values);
    if (question !== null) {
      // The text goes back into the box if the call fails, so nothing typed is lost.
      const value = textValue(answerText, offered !== null);
      answers.answer(seq, question, { text: answerText, value }, () => form.setValue("text", answerText));
      form.reset();
      return;
    }
    if (canContinue) {
      start(answerText, () => form.setValue("text", answerText));
      form.reset();
    }
  });

  const formError = form.formState.errors.text?.message ?? answers.error ?? stopError ?? startError;

  /** Voice input: transcribe the recorded blob and populate the text field. */
  const { transcribe } = useSTTTranscription();
  const voice = (
    <VoiceButton
      onBlob={async (blob) => {
        const transcript = await transcribe(blob);
        if (transcript) {
          form.setValue("text", transcript);
        }
      }}
      options={{ silenceTimeoutMs: 2000 }} // auto-stop after ~2s of silence
      showAudioLevel
    />
  );

  const composer = (
    <Composer
      frameBand={false}
      label="Reply to Metis"
      textarea={{
        ...form.register("text"),
        disabled: question === null ? !canSubmitPrompt : Boolean(gate.llmDisabled),
        placeholder,
      }}
      action={question !== null || canContinue || !active ? "send" : stopping ? "stopping" : "stop"}
      canSend={(question !== null ? canAnswer : canSubmitPrompt) && text.trim() !== ""}
      onSubmit={submit}
      onStop={stop}
      onBack={offered !== null ? () => setOtherSeq(null) : undefined}
      error={formError}
      voice={voice}
      above={
        gate.llmDisabled ? (
          <KeyGateNotice gate={gate} includeExa={false} />
        ) : question !== null && offered === null ? (
          <QuickReplies
            disabled={answers.pending}
            onReply={(value) => answers.answer(seq, question, { text: value, value: textValue(value, false) })}
            onStop={stop}
            stopping={stopping}
          />
        ) : canContinue ? (
          // Retry or continue starts a new run, so the LLM-key block applies here too.
          <KeyGateNotice gate={gate} includeExa={false} />
        ) : null
      }
    />
  );

  useReportRunBusy(idea.id, mode === "busy");
  const waiting = awaiting && !answeredHere;
  const owl = waiting ? "waiting" : mode === "busy" ? "working" : "idle";
  // Work that follows an unanswered question is part of that message, not a second one.
  const bodyInInterview = endsWithAgentQuestion(liveInterview);
  const bodyNode = (
    <RunMessageBody
      state={state}
      text={liveText.tail}
      streamLost={streamLost}
      sourceCount={sourceCount}
      retry={
        gate.llmDisabled ? (
          <RunNote>{KILL_SWITCH_TITLE}</RunNote>
        ) : (
          <StartRunButton label="Retry" pending={starting} onClick={() => start()} blocked={isLlmBlocked(gate)} />
        )
      }
      outputs={
        run.id === outputsRunId ? (
          <OutputCards
            ideaId={idea.id}
            ideaTitle={idea.title}
            runActive={active || state.status === "awaiting_user"}
            scoringStarted={state.steps.some((step) => step.node === SCORER_NODE)}
            researchStarted={researcherStarted}
            specStarted={specStarted}
            planStarted={planStarted}
            runId={run.id}
            runStatus={state.status}
            phaseReview={phaseReview}
          />
        ) : null
      }
      approval={
        <RunApprovals
          advice={advice}
          approval={approval}
          specReview={specReview}
          phaseReview={phaseReview}
          exportStep={exportStep}
          runId={run.id}
          ideaId={idea.id}
          ideaText={idea.raw_text}
          accepted={acceptedFor(suggestions.data ?? [], advice?.scoreRunId ?? "")}
          adviceChoices={answers.adviceChoices}
          decisions={answers.decisions}
          disabled={answers.pending}
          onAdvise={(value, decision) => answers.advise(seq, value, decision)}
          onDecide={(approved) => answers.decide(seq, approved)}
          onOpenSpec={() => openOutput("spec")}
          onOpenPhases={() => openOutput("plan")}
        />
      }
    />
  );
  return (
    <ConversationLayout
      idea={idea}
      owl={owl}
      sentCount={answers.sent.length + answers.decisions.length + answers.adviceChoices.length}
      scrollKey={`${state.status}:${state.steps.length}:${state.text.length}:${thread.messages.length}:${answers.decisions.length}:${answers.adviceChoices.length}:${history.length}`}
      interview={
        <InterviewMessages
          messages={liveInterview}
          leads={liveText.leads}
          trailing={bodyInInterview ? bodyNode : undefined}
          aside={<StageBadge stage={idea.stage} />}
          owl={owl}
        />
      }
      turns={
        <>
          {history.map((past) => (
            <PastRunTurn
              key={past.id}
              idea={idea}
              run={past}
              interview={byRun.get(past.id) ?? []}
              showOutputs={past.id === outputsRunId}
            />
          ))}
          {run.user_prompt ? <UserBubble text={run.user_prompt} /> : null}
        </>
      }
      composer={
        <RunDock
          mode={mode}
          working={{ label: runActivity(state), counter: stepCounter(state.steps), onStop: stop, stopping }}
          choice={{
            question: offered,
            disabled: answers.pending,
            onPick: pick,
            onOther: () => setOtherSeq(seq),
            onStop: stop,
            stopping,
          }}
          composer={composer}
          error={answers.error ?? stopError ?? startError}
        />
      }
      body={bodyNode}
      bodyInInterview={bodyInInterview}
    />
  );
}

/** An idea with no run yet: Start begins the first one. */
export function NoRunConversation({ idea }: { idea: Idea }) {
  const { start, pending, error } = useStartRunAction(idea.id);
  const gate = useKeyGate();
  return (
    <ConversationLayout
      idea={idea}
      composer={
        <Dock mode="text">
          <Composer
            frameBand={false}
            label="Reply to Metis"
            textarea={{ disabled: true, placeholder: NO_ANSWER_PLACEHOLDER }}
            action="send"
            canSend={false}
            onSubmit={(event) => event.preventDefault()}
            onStop={NOOP}
            error={error}
            above={<KeyGateNotice gate={gate} includeExa />}
          />
        </Dock>
      }
      body={
        <div className="flex items-center gap-2">
          <RunNote>{gate.llmDisabled ? KILL_SWITCH_TITLE : "No run yet."}</RunNote>
          {gate.llmDisabled ? null : (
            <StartRunButton label="Start" pending={pending} onClick={() => start()} blocked={isLlmBlocked(gate)} />
          )}
        </div>
      }
    />
  );
}
