import { useEffect, useRef } from "react";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import {
  HighlightStyle,
  StreamLanguage,
  syntaxHighlighting,
} from "@codemirror/language";
import { stex } from "@codemirror/legacy-modes/mode/stex";
import { EditorState } from "@codemirror/state";
import {
  EditorView,
  highlightActiveLine,
  keymap,
  lineNumbers,
  placeholder,
} from "@codemirror/view";
import { tags } from "@lezer/highlight";

export interface CodeMirrorEditorProps {
  value: string;
  readOnly?: boolean;
  placeholderText?: string;
  onChange: (nextValue: string) => void;
  onSaveShortcut?: () => void;
}

const latexHighlight = HighlightStyle.define([
  { tag: tags.keyword, color: "var(--cm-keyword)", fontWeight: "600" },
  { tag: tags.comment, color: "var(--cm-comment)", fontStyle: "italic" },
  { tag: tags.string, color: "var(--cm-string)" },
  { tag: tags.bracket, color: "var(--cm-bracket)" },
  { tag: tags.number, color: "var(--cm-number)" },
  { tag: tags.atom, color: "var(--cm-atom)" },
]);

const editorTheme = EditorView.theme({
  "&": {
    height: "100%",
    backgroundColor: "var(--editor-bg)",
    color: "var(--text-primary)",
    fontSize: "14px",
    fontFamily: '"JetBrains Mono", "SF Mono", ui-monospace, Menlo, monospace',
  },
  ".cm-scroller": {
    overflow: "auto",
    lineHeight: "1.65",
    padding: "12px 0",
  },
  ".cm-content": {
    padding: "0 16px",
    caretColor: "var(--accent)",
  },
  ".cm-gutters": {
    backgroundColor: "var(--editor-gutter)",
    color: "var(--text-muted)",
    borderRight: "1px solid var(--border-subtle)",
    paddingRight: "6px",
  },
  ".cm-activeLine": {
    backgroundColor: "var(--editor-active-line)",
  },
  ".cm-activeLineGutter": {
    backgroundColor: "var(--editor-active-line)",
    color: "var(--text-primary)",
  },
  "&.cm-focused": {
    outline: "none",
  },
});

export function CodeMirrorEditor({
  value,
  readOnly = false,
  placeholderText = "Mulai menulis naskah LaTeX di sini... Gunakan \\cite{key} untuk sitasi otomatis.",
  onChange,
  onSaveShortcut,
}: CodeMirrorEditorProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const onChangeRef = useRef(onChange);
  const onSaveRef = useRef(onSaveShortcut);

  onChangeRef.current = onChange;
  onSaveRef.current = onSaveShortcut;

  useEffect(() => {
    const container = hostRef.current;
    if (!container) return;

    const saveBinding = keymap.of([
      {
        key: "Mod-s",
        preventDefault: true,
        run: () => {
          onSaveRef.current?.();
          return true;
        },
      },
    ]);

    const state = EditorState.create({
      doc: value,
      extensions: [
        lineNumbers(),
        highlightActiveLine(),
        history(),
        StreamLanguage.define(stex),
        syntaxHighlighting(latexHighlight),
        editorTheme,
        placeholder(placeholderText),
        EditorState.readOnly.of(readOnly),
        EditorView.editable.of(!readOnly),
        EditorView.lineWrapping,
        saveBinding,
        keymap.of([...defaultKeymap, ...historyKeymap]),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) {
            onChangeRef.current(update.state.doc.toString());
          }
        }),
      ],
    });

    const view = new EditorView({ state, parent: container });
    viewRef.current = view;

    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // Rebuild cleanly when readOnly or placeholder changes
  }, [readOnly, placeholderText]);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    if (current !== value) {
      view.dispatch({
        changes: { from: 0, to: current.length, insert: value },
      });
    }
  }, [value]);

  return (
    <div
      ref={hostRef}
      className="cm-host"
      data-testid="codemirror-editor"
      aria-label="LaTeX Manuscript Editor"
    />
  );
}
