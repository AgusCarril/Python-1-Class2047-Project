import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient } from '@angular/common/http';
import { AppComponent } from './app/app';

bootstrapApplication(AppComponent, { providers: [provideHttpClient()] })
  .catch((error: unknown) => console.error('No se pudo iniciar FinTrack Pro', error));

