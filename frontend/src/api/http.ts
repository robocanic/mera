import type {
  BootstrapResponse,
  ConversationListResponse,
  ConversationResponse,
  ConversationSubmitRequest,
  ConversationUpdate,
  EntityId,
  FileListQuery,
  FileListResponse,
  FileSummary,
  FileUploadCompleteRequest,
  FileUploadInitRequest,
  FileUploadInitResponse,
  FileUploadPartsRequest,
  FileUploadPartsResponse,
  LoginRequest,
  RegisterRequest,
  TurnListResponse,
  TurnMessagesResponse,
  TurnResponse,
  TurnSubmissionResponse,
} from "@/types";

import { type AuthApi, createAuthApi } from "./auth";
import {
  type ApiClientAuthContext,
  ApiError,
  BaseHttpTransport,
  BrowserHttpTransport,
  DEFAULT_HTTP_TIMEOUT_MS,
  HttpClientCore,
  type HttpMethod,
  type HttpRequest,
  type HttpResponse,
} from "./client";
import {
  type ConversationsApi,
  type ListQuery,
  createConversationsApi,
} from "./conversations";
import { type FilesApi, createFilesApi } from "./files";
import { type TurnsApi, createTurnsApi } from "./turns";

export {
  ApiError,
  BaseHttpTransport,
  BrowserHttpTransport,
  DEFAULT_HTTP_TIMEOUT_MS,
  HttpClientCore,
  type ApiClientAuthContext,
  type HttpMethod,
  type HttpRequest,
  type HttpResponse,
  type ListQuery,
};

let browserCsrfToken: () => string | null = () => null;
let browserUnauthorizedHandler: () => Promise<void> = async () => undefined;
let browserCsrfRefresher: (() => Promise<string | null>) | undefined = undefined;

export function configureBrowserApiAuthentication(
  context: ApiClientAuthContext,
): void {
  browserCsrfToken = context.getCsrfToken;
  browserUnauthorizedHandler = context.onUnauthorized;
  browserCsrfRefresher = context.refreshCsrfToken;
}

export function notifyBrowserUnauthorized(): Promise<void> {
  return browserUnauthorizedHandler();
}

export class ApiClient implements FilesApi {
  readonly #authApi: AuthApi;
  readonly #conversationsApi: ConversationsApi;
  readonly #filesApi: FilesApi;
  readonly #turnsApi: TurnsApi;

  public constructor(
    transport: BaseHttpTransport,
    auth: ApiClientAuthContext = {
      getCsrfToken: () => null,
      onUnauthorized: async () => undefined,
    },
  ) {
    const core = new HttpClientCore(transport, auth);
    this.#authApi = createAuthApi(core);
    this.#conversationsApi = createConversationsApi(core);
    this.#filesApi = createFilesApi(core);
    this.#turnsApi = createTurnsApi(core);
  }

  public getBootstrap(signal?: AbortSignal): Promise<BootstrapResponse> {
    return this.#authApi.getBootstrap(signal);
  }

  public register(
    input: RegisterRequest,
    signal?: AbortSignal,
  ): Promise<BootstrapResponse> {
    return this.#authApi.register(input, signal);
  }

  public login(
    input: LoginRequest,
    signal?: AbortSignal,
  ): Promise<BootstrapResponse> {
    return this.#authApi.login(input, signal);
  }

  public logout(signal?: AbortSignal): Promise<void> {
    return this.#authApi.logout(signal);
  }

  public listConversations(
    query: ListQuery = {},
    signal?: AbortSignal,
  ): Promise<ConversationListResponse> {
    return this.#conversationsApi.listConversations(query, signal);
  }

  public submitConversationTurn(
    input: ConversationSubmitRequest,
    signal?: AbortSignal,
  ): Promise<TurnSubmissionResponse> {
    return this.#conversationsApi.submitConversationTurn(input, signal);
  }

  public getConversation(
    conversationId: EntityId,
    signal?: AbortSignal,
  ): Promise<ConversationResponse> {
    return this.#conversationsApi.getConversation(conversationId, signal);
  }

  public updateConversation(
    conversationId: EntityId,
    input: ConversationUpdate,
    signal?: AbortSignal,
  ): Promise<ConversationResponse> {
    return this.#conversationsApi.updateConversation(
      conversationId,
      input,
      signal,
    );
  }

  public deleteConversation(
    conversationId: EntityId,
    signal?: AbortSignal,
  ): Promise<void> {
    return this.#conversationsApi.deleteConversation(conversationId, signal);
  }

  public listTurns(
    conversationId: EntityId,
    query: ListQuery = {},
    signal?: AbortSignal,
  ): Promise<TurnListResponse> {
    return this.#turnsApi.listTurns(conversationId, query, signal);
  }

  public getTurn(
    conversationId: EntityId,
    turnId: EntityId,
    signal?: AbortSignal,
  ): Promise<TurnResponse> {
    return this.#turnsApi.getTurn(conversationId, turnId, signal);
  }

  public listTurnMessages(
    conversationId: EntityId,
    turnIds: readonly EntityId[],
    signal?: AbortSignal,
  ): Promise<TurnMessagesResponse> {
    return this.#turnsApi.listTurnMessages(conversationId, turnIds, signal);
  }

  public initFileUpload(
    input: FileUploadInitRequest,
    signal?: AbortSignal,
  ): Promise<FileUploadInitResponse> {
    return this.#filesApi.initFileUpload(input, signal);
  }

  public presignUploadParts(
    fileId: EntityId,
    input: FileUploadPartsRequest,
    signal?: AbortSignal,
  ): Promise<FileUploadPartsResponse> {
    return this.#filesApi.presignUploadParts(fileId, input, signal);
  }

  public completeFileUpload(
    fileId: EntityId,
    input: FileUploadCompleteRequest = {},
    signal?: AbortSignal,
  ): Promise<FileSummary> {
    return this.#filesApi.completeFileUpload(fileId, input, signal);
  }

  public listConversationFiles(
    conversationId: EntityId,
    query: FileListQuery = {},
    signal?: AbortSignal,
  ): Promise<FileListResponse> {
    return this.#filesApi.listConversationFiles(conversationId, query, signal);
  }

  public getFile(fileId: EntityId, signal?: AbortSignal): Promise<FileSummary> {
    return this.#filesApi.getFile(fileId, signal);
  }

  public deleteFile(fileId: EntityId, signal?: AbortSignal): Promise<void> {
    return this.#filesApi.deleteFile(fileId, signal);
  }
}

export const apiClient = new ApiClient(new BrowserHttpTransport(), {
  getCsrfToken: () => browserCsrfToken(),
  onUnauthorized: () => browserUnauthorizedHandler(),
  refreshCsrfToken: () =>
    browserCsrfRefresher === undefined
      ? Promise.resolve(null)
      : browserCsrfRefresher(),
});
