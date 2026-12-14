declare module "markdown-it" {
  export type MarkdownItOptions = Readonly<{
    html?: boolean;
    linkify?: boolean;
    breaks?: boolean;
    typographer?: boolean;
  }>;

  export type LinkifyOptions = Readonly<{
    fuzzyLink?: boolean;
    fuzzyIP?: boolean;
    fuzzyEmail?: boolean;
  }>;

  export interface LinkifyInstance {
    set(options: LinkifyOptions): this;
  }

  export default class MarkdownIt {
    public readonly linkify: LinkifyInstance;
    public constructor(options?: MarkdownItOptions);
    public render(source: string): string;
  }
}
