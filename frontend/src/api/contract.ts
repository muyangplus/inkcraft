// Type helpers over the generated OpenAPI types. Regenerate schema.d.ts with `npm run gen:api`.

import type { components, paths } from './schema';

/** Request and response models by their backend name. */
export type Schemas = components['schemas'];

export type Method = 'get' | 'post' | 'put' | 'patch' | 'delete';

/** Paths that support method `M`. */
export type PathFor<M extends Method> = {
  [P in keyof paths]: paths[P] extends Record<M, object> ? P : never;
}[keyof paths];

type Operation<M extends Method, P extends PathFor<M>> = paths[P][M];

type JsonOf<T> = T extends { content: { 'application/json': infer Body } } ? Body : never;

type SuccessOf<T> = T extends { responses: infer R } ? R[keyof R & (200 | 201 | 202)] : never;

/** JSON body returned on success. */
export type ApiResult<M extends Method, P extends PathFor<M>> = JsonOf<SuccessOf<Operation<M, P>>>;

type ParamsOf<T, K extends 'path' | 'query'> = T extends { parameters: infer Params }
  ? K extends keyof Params
    ? Exclude<Params[K], undefined>
    : never
  : never;

type RequestBodyOf<T> = T extends { requestBody?: never }
  ? { body?: never }
  : T extends { requestBody: { content: { 'application/json': infer Body } } }
    ? { body: Body }
    : { body: FormData };

type PathParamsOf<T> = [ParamsOf<T, 'path'>] extends [never]
  ? { path?: never }
  : { path: ParamsOf<T, 'path'> };

type QueryOf<T> = [ParamsOf<T, 'query'>] extends [never]
  ? { query?: never }
  : { query?: ParamsOf<T, 'query'> };

/** Path parameters, query string, and body the operation accepts. */
export type ApiOptions<M extends Method, P extends PathFor<M>> = PathParamsOf<Operation<M, P>> &
  QueryOf<Operation<M, P>> &
  RequestBodyOf<Operation<M, P>>;
