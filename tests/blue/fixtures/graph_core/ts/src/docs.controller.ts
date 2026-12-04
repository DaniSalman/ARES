import { Body, Controller, Get, Param, Put, UseGuards } from '@nestjs/common';
import { AuthGuard } from './auth.guard';
import { RolesGuard } from './roles.guard';
import { DocsService } from './docs.service';
import { UpdateDocDto } from './dto';

@Controller('docs')
@UseGuards(AuthGuard)
export class DocsController {
  constructor(private readonly docsService: DocsService) {}

  @Get(':id')
  findOne(@Param('id') id: string) {
    return this.docsService.findOne(id);
  }

  @Put(':id')
  @UseGuards(RolesGuard)
  update(@Param('id') id: string, @Body() dto: UpdateDocDto) {
    return this.docsService.update(id, dto);
  }
}
