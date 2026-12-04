<?php

use App\Http\Controllers\DocController;
use Illuminate\Support\Facades\Route;

Route::get('/docs/{doc}', [DocController::class, 'show'])->middleware('auth');
Route::put('/docs/{doc}', [DocController::class, 'update'])->middleware('auth');
Route::get('/open/{doc}', [DocController::class, 'show']);
