// JASSUB worker entry: patch canvas contexts first (see jassubContext.ts), then run the stock worker.
// ES imports run in order, so the patch is in place before the worker can create a context.
import './jassubWorkerPatch'
import 'jassub/dist/worker/worker.js'
