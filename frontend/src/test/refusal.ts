import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios'

/** A refusal as `webClient` hands it on: the server's sentence, and the setting it is about. */
export function refusal(message: string, field: string | null): AxiosError {
  const config = { headers: new AxiosHeaders() }
  const response: AxiosResponse = {
    data: { status: 'error', message, field },
    status: 400,
    statusText: '',
    headers: {},
    config,
  }
  return new AxiosError(message, undefined, config, undefined, response)
}
