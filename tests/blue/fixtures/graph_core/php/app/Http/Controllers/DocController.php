<?php

namespace App\Http\Controllers;

use App\Http\Requests\UpdateDocRequest;
use App\Models\Doc;

class DocController extends Controller
{
    public function show(Doc $doc)
    {
        return Doc::find($doc->id);
    }

    public function update(UpdateDocRequest $request, Doc $doc)
    {
        $this->authorize('update', $doc);
        $doc->update($request->validated());
        return $doc;
    }
}
