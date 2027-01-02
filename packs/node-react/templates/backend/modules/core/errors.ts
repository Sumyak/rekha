/** What a person or the front end is told when something can't be done: `throw new Refused(409, "Already paid.")`.
 * The API answers with that status and `{ "detail": "Already paid." }`. */
export class Refused extends Error {
  readonly statusCode: number;

  constructor(statusCode: 400 | 401 | 403 | 404 | 409 | 410 | 413 | 422 | 429, detail: string) {
    super(detail);
    this.statusCode = statusCode;
  }
}
